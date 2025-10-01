# app/main.py
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional
from app.db import supabase, BUCKET
from app.classifier import classify_text

app = FastAPI(title="TaxMax API", version="0.1.0")

# Allow requests from Flutter app later
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# -----------------------
# Health Check
# -----------------------
@app.get("/health")
def health():
    return {"ok": True, "service": "taxmax-backend"}


# -----------------------
# Classify OCR text
# -----------------------
@app.post("/classify")
async def classify(
    ocr_text: str = Form(...),
    amount: Optional[float] = Form(None),
    merchant: Optional[str] = Form(None),
):
    category, confidence, rationale = classify_text(ocr_text or "")
    return {
        "category": category,
        "confidence": confidence,
        "rationale": rationale,
        "amount": amount,
        "merchant": merchant,
    }


# -----------------------
# Ingest Receipt (upload + classify + store metadata)
# -----------------------
@app.post("/ingest")
async def ingest_receipt(
    user_id: str = Form(...),
    ocr_text: Optional[str] = Form(""),
    amount: Optional[float] = Form(None),
    merchant: Optional[str] = Form(None),
    file: UploadFile = File(...),
):
    path = f"{user_id}/{file.filename}"
    file_bytes = await file.read()

    try:
        # 1. Upload to Supabase Storage
        upload_result = supabase.storage.from_(BUCKET).upload(
            path=path,
            file=file_bytes,
            file_options={
                "content-type": file.content_type or "image/jpeg",
                "upsert": "true",
            },
        )

        # 2. Save receipt metadata
        receipt = supabase.table("receipts").insert({
            "user_id": user_id,
            "file_url": path,
            "ocr_text": ocr_text,
            "amount": amount,
            "merchant": merchant,
        }).execute()

        if not receipt.data:
            return {"status": "error", "detail": "Receipt insert failed"}

        receipt_id = receipt.data[0]["id"]

        # 3. Run AI classification (rule-based now, later ML)
        category, confidence, rationale = classify_text(ocr_text or "")

        classification = supabase.table("receipt_classifications").insert({
            "receipt_id": receipt_id,
            "ai_guess": category,
            "confidence": confidence,
            "user_category": category,       # default = AI guess
            "is_user_corrected": False,      # user can fix later
            "rationale": rationale,
            "needs_review": confidence < 0.7 # flag low confidence
        }).execute()

        return {
            "status": "ok",
            "upload": str(upload_result),
            "receipt": receipt.data[0],
            "classification": classification.data[0] if classification.data else None,
        }

    except Exception as e:
        return {"status": "error", "detail": str(e)}


# -----------------------
# Feedback (store corrections for training)
# -----------------------
@app.post("/feedback")
async def feedback(
    receipt_id: str = Form(...),
    ai_guess: str = Form(...),
    user_category: str = Form(...),
    confidence: float = Form(...),
    rationale: str = Form("")
):
    result = supabase.table("receipt_classifications").insert({
        "receipt_id": receipt_id,
        "ai_guess": ai_guess,
        "confidence": confidence,
        "user_category": user_category,
        "is_user_corrected": ai_guess != user_category,
        "rationale": rationale
    }).execute()

    return {"status": "ok", "saved": result.data[0] if result.data else None}


# -----------------------
# Progress (sum by category vs caps)
# -----------------------
@app.get("/progress/{user_id}")
def get_progress(user_id: str):
    result = supabase.table("relief_progress").select("*").eq("user_id", user_id).execute()
    return result.data

# -----------------------
# Tax Report (PDF export with tips)
# -----------------------
from fastapi.responses import FileResponse
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
import tempfile

@app.get("/report/{user_id}")
def generate_report(user_id: str, year: int = 2025):
    progress = supabase.table("relief_progress").select("*").eq("user_id", user_id).eq("year", year).execute().data
    receipts = supabase.table("receipts").select("*").eq("user_id", user_id).execute().data

    tmpfile = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    doc = SimpleDocTemplate(tmpfile.name, pagesize=A4)
    styles = getSampleStyleSheet()
    elements = []

    # Title
    elements.append(Paragraph(f"Tax Relief Report ({year})", styles["Title"]))
    elements.append(Spacer(1, 20))

    # Summary
    total_claimed = sum(row["claimed_amount"] for row in progress)
    summary_data = [
        ["Total Claimed", f"RM {total_claimed:,.2f}"],
        ["Receipts Uploaded", len(receipts)]
    ]
    summary_table = Table(summary_data, colWidths=[200, 200])
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.lightgrey),
        ("GRID", (0,0), (-1,-1), 1, colors.black)
    ]))
    elements.append(summary_table)
    elements.append(Spacer(1, 20))

    # Category Breakdown with Tips
    elements.append(Paragraph("Category Breakdown", styles["Heading2"]))
    cat_data = [["Category", "Claimed", "Cap", "Remaining", "Eligibility Notes", "Tips"]]
    for row in progress:
        remaining = row["cap_amount"] - row["claimed_amount"]
        if row["claimed_amount"] == 0:
            tip = "❌ No claims yet — you may be missing out."
        elif remaining > 0:
            tip = f"⚠ RM {remaining:.2f} still available."
        else:
            tip = "✅ Fully utilized."
        cat_data.append([
            row["category"],
            f"RM {row['claimed_amount']:.2f}",
            f"RM {row['cap_amount']:.2f}",
            f"RM {remaining:.2f}",
            row.get("eligibility_notes", ""),
            tip
        ])
    cat_table = Table(cat_data, colWidths=[100, 80, 80, 80, 120, 140])
    cat_table.setStyle(TableStyle([("GRID", (0,0), (-1,-1), 1, colors.black)]))
    elements.append(cat_table)
    elements.append(Spacer(1, 20))

    # Receipts List
    elements.append(Paragraph("Receipts", styles["Heading2"]))
    rec_data = [["Merchant", "Amount", "Uploaded At", "File URL"]]
    for r in receipts:
        rec_data.append([
            r.get("merchant", ""),
            f"RM {r['amount']:.2f}" if r["amount"] else "-",
            str(r["uploaded_at"]),
            r["file_url"]
        ])
    rec_table = Table(rec_data, colWidths=[100, 80, 120, 180])
    rec_table.setStyle(TableStyle([("GRID", (0,0), (-1,-1), 1, colors.black)]))
    elements.append(rec_table)

    doc.build(elements)

    return FileResponse(tmpfile.name, filename=f"tax_report_{year}_{user_id}.pdf", media_type="application/pdf")
