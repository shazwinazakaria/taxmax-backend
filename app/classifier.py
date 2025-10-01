# app/classifier.py
from typing import Tuple

CATEGORY_KEYWORDS = {
    "Medical Expenses": ["clinic", "hospital", "medicine", "pharmacy", "watsons", "guardian", "doctor"],
    "Parent Care": ["parent", "ibu", "ayah", "bapa", "mak", "abah"],
    "Lifestyle": ["sports", "adidas", "nike", "broadband", "internet", "computer", "laptop", "gym", "fitness"],
    "Child Care Fees": ["kindergarten", "tadika", "daycare", "taska", "nursery"],
    "Education Fees": ["tuition", "course", "university", "kolej", "mohe", "school fees"],
    "Books": ["book", "books", "magazine", "journal", "newspaper", "mph", "kinokuniya", "novel"],
    "PRS / SSPN": ["prs", "sspn", "tabung pendidikan", "retirement"],
}

def classify_text(ocr_text: str) -> Tuple[str, float, str]:
    if not ocr_text:
        return "Other", 0.0, "No text provided"

    text = ocr_text.lower()
    for category, keywords in CATEGORY_KEYWORDS.items():
        for kw in keywords:
            if kw in text:
                return category, 0.8, f"Matched keyword: {kw}"

    return "Other", 0.3, "No keyword match"
