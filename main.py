
import os
import json
import re
import smtplib

from pathlib import Path
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr

from dotenv import load_dotenv
from groq import Groq

from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel, Field

from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Text,
    DateTime
)
from sqlalchemy.orm import sessionmaker, declarative_base, Session


# --------------------------------------------------
# 1. CONFIGURATION
# --------------------------------------------------

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is missing from .env")

if not GROQ_API_KEY:
    raise RuntimeError("GROQ_API_KEY is missing from .env")

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()

groq_client = Groq(api_key=GROQ_API_KEY)

MODEL_NAME = "openai/gpt-oss-20b"

app = FastAPI(
    title="Maharshi Udyog Sales Enquiry Management",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent


# --------------------------------------------------
# 2. DATABASE MODEL
# --------------------------------------------------

class Enquiry(Base):
    __tablename__ = "enquiries"

    id = Column(Integer, primary_key=True, index=True)

    customer_message = Column(Text, nullable=False)
    source = Column(String(50), default="website")

    customer_name = Column(String(150), nullable=True)
    company = Column(String(200), nullable=True)
    email = Column(String(255), nullable=True)
    country = Column(String(100), nullable=True)
    mobile = Column(String(30), nullable=True)
    required_machine = Column(Text, nullable=True)

    category = Column(String(50), nullable=True)
    priority = Column(String(20), nullable=True)

    email_subject = Column(String(255), nullable=True)
    email_body = Column(Text, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )


Base.metadata.create_all(bind=engine)


# --------------------------------------------------
# 3. DATABASE SESSION
# --------------------------------------------------

def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


# --------------------------------------------------
# 4. REQUEST MODEL
# --------------------------------------------------

class EnquiryCreate(BaseModel):
    customer_message: str = Field(min_length=5)
    source: str = "website"


# --------------------------------------------------
# 5. AI JSON HELPER
# --------------------------------------------------

def ask_ai_json(system_prompt, user_prompt):

    response = groq_client.chat.completions.create(
        model=MODEL_NAME,
        messages=[
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": user_prompt
            }
        ],
        response_format={"type": "json_object"},
        temperature=0
    )

    content = response.choices[0].message.content

    if not content:
        raise ValueError("AI returned an empty response")

    return json.loads(content)


# --------------------------------------------------
# 6. EXTRACT CUSTOMER DETAILS
# --------------------------------------------------

def extract_customer_details(message):

    system_prompt = """
You are an AI assistant for Maharshi Udyog,
a labelling and packaging machinery company.

Extract customer information from the enquiry.

Return valid JSON with exactly these keys:
customer_name, company, email, country, mobile, required_machine.

Use null when information is not provided.
Do not invent customer information.

required_machine should identify the machine or product
the customer is interested in.
"""

    result = ask_ai_json(
        system_prompt,
        message
    )

    return {
        "customer_name": result.get("customer_name"),
        "company": result.get("company"),
        "email": result.get("email"),
        "country": result.get("country"),
        "mobile": result.get("mobile"),
        "required_machine": result.get("required_machine")
    }


# --------------------------------------------------
# 7. CLASSIFY ENQUIRY
# --------------------------------------------------

def classify_enquiry(message):

    system_prompt = """
Classify the customer enquiry into exactly one category.

Allowed categories:
1. New machine enquiry
2. Spare parts enquiry
3. Service enquiry
4. General enquiry

Rules:
- New machine enquiry: customer wants to purchase a machine.
- Spare parts enquiry: customer needs machine parts.
- Service enquiry: repair, maintenance, installation or support.
- General enquiry: general information or unrelated requests.

Return JSON:
{"category": "one allowed category"}
"""

    result = ask_ai_json(
        system_prompt,
        message
    )

    allowed = [
        "New machine enquiry",
        "Spare parts enquiry",
        "Service enquiry",
        "General enquiry"
    ]

    category = result.get("category")

    if category not in allowed:
        return "General enquiry"

    return category


# --------------------------------------------------
# 8. ASSIGN PRIORITY
# --------------------------------------------------

def assign_priority(message, category):

    text = message.lower()

    urgent_terms = [
        "urgent",
        "urgently",
        "asap",
        "immediately",
        "emergency",
        "as soon as possible",
        "right away",
        "production stopped",
        "machine stopped",
        "machine breakdown",
        "critical"
    ]

    # Explicit urgency takes priority over AI prediction.
    if any(term in text for term in urgent_terms):
        return "High"

    system_prompt = """
You are a sales enquiry priority classifier.

Assign exactly one priority:
High, Medium, or Low.

HIGH:
- Production has stopped.
- Critical machine breakdown.
- Immediate purchase or replacement.
- Serious deadline or emergency.

MEDIUM:
- Genuine machine purchase enquiry.
- Quotation request.
- Normal service or spare parts requirement.
- Technical specification request.

LOW:
- General information.
- Catalogue request.
- Company profile request.
- Non-specific enquiry.

Return JSON:
{"priority": "High or Medium or Low"}

Do not treat every purchase enquiry as High.
"""

    result = ask_ai_json(
        system_prompt,
        f"Category: {category}\nCustomer enquiry: {message}"
    )

    priority = result.get("priority")

    if priority not in ["High", "Medium", "Low"]:
        return "Medium"

    return priority


# --------------------------------------------------
# 9. GENERATE FOLLOW-UP EMAIL
# --------------------------------------------------

def generate_followup_email(
    customer_name,
    company,
    machine,
    category,
    priority,
    message
):

    system_prompt = """
You write professional customer follow-up emails
for Maharshi Udyog, a labelling and packaging machinery company.

Generate a concise, polite and professional email.

Return JSON with exactly:
subject
body

Rules:
- Do not invent prices, discounts, delivery dates or specifications.
- Acknowledge the customer's actual enquiry.
- Do not mention internal priority.
- Do not mention AI.
- Do not include a greeting or signature.
- Ask for additional details only when genuinely useful.
"""

    user_prompt = f"""
Customer name: {customer_name or "Customer"}
Company: {company or "Not provided"}
Machine: {machine or "Not specified"}
Category: {category}
Priority: {priority}

Original enquiry:
{message}
"""

    result = ask_ai_json(
        system_prompt,
        user_prompt
    )

    subject = result.get("subject")
    body = result.get("body")

    if not subject or not body:
        raise ValueError("AI did not generate a valid email")

    if customer_name and customer_name.strip():
        greeting = f"Dear {customer_name.strip()},"
    else:
        greeting = "Hello,"

    sender_name = os.getenv(
        "SENDER_NAME",
        "Maharshi Udyog Sales Team"
    )

    sender_email = os.getenv("SENDER_EMAIL", "")
    company_phone = os.getenv("COMPANY_PHONE", "")

    signature = f"\n\nBest regards,\n{sender_name}"

    if company_phone:
        signature += f"\nPhone: {company_phone}"

    if sender_email:
        signature += f"\nEmail: {sender_email}"

    final_body = greeting + "\n\n" + body.strip() + signature

    return {
        "subject": subject.strip(),
        "body": final_body
    }


# --------------------------------------------------
# 10. PROCESS ENQUIRY WITH AI
# --------------------------------------------------

def process_enquiry(enquiry):

    message = enquiry.customer_message

    details = extract_customer_details(message)

    enquiry.customer_name = details["customer_name"]
    enquiry.company = details["company"]
    enquiry.email = details["email"]
    enquiry.country = details["country"]
    enquiry.mobile = details["mobile"]
    enquiry.required_machine = details["required_machine"]

    enquiry.category = classify_enquiry(message)

    enquiry.priority = assign_priority(
        message,
        enquiry.category
    )

    email_data = generate_followup_email(
        customer_name=enquiry.customer_name,
        company=enquiry.company,
        machine=enquiry.required_machine,
        category=enquiry.category,
        priority=enquiry.priority,
        message=message
    )

    enquiry.email_subject = email_data["subject"]
    enquiry.email_body = email_data["body"]

    return enquiry


# --------------------------------------------------
# 11. HEALTH AND DASHBOARD
# --------------------------------------------------

@app.get("/")
def home():
    return {
        "message": "Maharshi Udyog API is running"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.get("/db-check")
def db_check(db: Session = Depends(get_db)):
    try:
        db.execute(__import__("sqlalchemy").text("SELECT 1"))
        return {"database": "connected"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/dashboard")
def dashboard():
    return FileResponse(BASE_DIR / "index.html")


# --------------------------------------------------
# 12. CREATE ENQUIRY
# --------------------------------------------------

@app.post("/enquiries")
def create_enquiry(
    data: EnquiryCreate,
    db: Session = Depends(get_db)
):

    enquiry = Enquiry(
        customer_message=data.customer_message,
        source=data.source
    )

    db.add(enquiry)
    db.commit()
    db.refresh(enquiry)

    try:
        process_enquiry(enquiry)

        db.commit()
        db.refresh(enquiry)

        return {
            "message": "Enquiry saved and processed successfully",
            "enquiry": enquiry
        }

    except Exception as e:

        db.rollback()

        return {
            "message": "Enquiry saved, but AI processing failed. Use the retry endpoint.",
            "enquiry_id": enquiry.id,
            "processing_error": str(e)
        }


# --------------------------------------------------
# 13. GET ALL ENQUIRIES
# --------------------------------------------------

@app.get("/enquiries")
def get_enquiries(db: Session = Depends(get_db)):

    return (
        db.query(Enquiry)
        .order_by(Enquiry.id.desc())
        .all()
    )


# --------------------------------------------------
# 14. GET SINGLE ENQUIRY
# --------------------------------------------------

@app.get("/enquiries/{enquiry_id}")
def get_enquiry(
    enquiry_id: int,
    db: Session = Depends(get_db)
):

    enquiry = db.query(Enquiry).filter(
        Enquiry.id == enquiry_id
    ).first()

    if not enquiry:
        raise HTTPException(
            status_code=404,
            detail="Enquiry not found"
        )

    return enquiry


# --------------------------------------------------
# 15. UPDATE ENQUIRY
# --------------------------------------------------

@app.put("/enquiries/{enquiry_id}")
def update_enquiry(
    enquiry_id: int,
    data: EnquiryCreate,
    db: Session = Depends(get_db)
):

    enquiry = db.query(Enquiry).filter(
        Enquiry.id == enquiry_id
    ).first()

    if not enquiry:
        raise HTTPException(
            status_code=404,
            detail="Enquiry not found"
        )

    enquiry.customer_message = data.customer_message
    enquiry.source = data.source

    # Clear old AI results before reprocessing.
    enquiry.customer_name = None
    enquiry.company = None
    enquiry.email = None
    enquiry.country = None
    enquiry.mobile = None
    enquiry.required_machine = None
    enquiry.category = None
    enquiry.priority = None
    enquiry.email_subject = None
    enquiry.email_body = None

    db.commit()

    try:
        process_enquiry(enquiry)

        db.commit()
        db.refresh(enquiry)

        return {
            "message": "Enquiry updated and AI reprocessed successfully",
            "enquiry": enquiry
        }

    except Exception as e:

        db.rollback()

        return {
            "message": "Enquiry was updated, but AI processing failed. Use retry.",
            "enquiry_id": enquiry_id,
            "processing_error": str(e)
        }


# --------------------------------------------------
# 16. DELETE ENQUIRY
# --------------------------------------------------

@app.delete("/enquiries/{enquiry_id}")
def delete_enquiry(
    enquiry_id: int,
    db: Session = Depends(get_db)
):

    enquiry = db.query(Enquiry).filter(
        Enquiry.id == enquiry_id
    ).first()

    if not enquiry:
        raise HTTPException(
            status_code=404,
            detail="Enquiry not found"
        )

    db.delete(enquiry)
    db.commit()

    return {
        "message": "Enquiry deleted successfully",
        "enquiry_id": enquiry_id
    }


# --------------------------------------------------
# 17. RETRY AI PROCESSING
# --------------------------------------------------

@app.post("/enquiries/{enquiry_id}/extract")
def retry_ai_processing(
    enquiry_id: int,
    db: Session = Depends(get_db)
):

    enquiry = db.query(Enquiry).filter(
        Enquiry.id == enquiry_id
    ).first()

    if not enquiry:
        raise HTTPException(
            status_code=404,
            detail="Enquiry not found"
        )

    try:
        process_enquiry(enquiry)

        db.commit()
        db.refresh(enquiry)

        return {
            "message": "AI processing completed successfully",
            "enquiry": enquiry
        }

    except Exception as e:

        db.rollback()

        raise HTTPException(
            status_code=502,
            detail=f"AI processing failed: {str(e)}"
        )


# --------------------------------------------------
# 18. GET GENERATED FOLLOW-UP EMAIL
# --------------------------------------------------

@app.get("/enquiries/{enquiry_id}/email")
def get_enquiry_email(
    enquiry_id: int,
    db: Session = Depends(get_db)
):

    enquiry = db.query(Enquiry).filter(
        Enquiry.id == enquiry_id
    ).first()

    if not enquiry:
        raise HTTPException(
            status_code=404,
            detail="Enquiry not found"
        )

    return {
        "enquiry_id": enquiry.id,
        "recipient": enquiry.email,
        "subject": enquiry.email_subject,
        "body": enquiry.email_body
    }


# --------------------------------------------------
# 19. SEND EMAIL
# --------------------------------------------------

def send_followup_email(recipient, subject, body):

    sender_email = os.getenv("SENDER_EMAIL")
    sender_password = os.getenv("SENDER_PASSWORD")
    sender_name = os.getenv(
        "SENDER_NAME",
        "Maharshi Udyog Sales Team"
    )

    if not sender_email or not sender_password:
        raise ValueError("Email credentials are missing from .env")

    email_message = EmailMessage()

    email_message["From"] = formataddr(
        (sender_name, sender_email)
    )

    email_message["To"] = recipient
    email_message["Subject"] = subject

    email_message.set_content(body)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:

        server.login(
            sender_email,
            sender_password
        )

        server.send_message(email_message)


@app.post("/enquiries/{enquiry_id}/send-email")
def send_enquiry_email(
    enquiry_id: int,
    db: Session = Depends(get_db)
):

    enquiry = db.query(Enquiry).filter(
        Enquiry.id == enquiry_id
    ).first()

    if not enquiry:
        raise HTTPException(
            status_code=404,
            detail="Enquiry not found"
        )

    if not enquiry.email:
        raise HTTPException(
            status_code=400,
            detail="Customer email address is not available"
        )

    if not enquiry.email_subject or not enquiry.email_body:
        raise HTTPException(
            status_code=400,
            detail="Follow-up email has not been generated"
        )

    try:

        send_followup_email(
            enquiry.email,
            enquiry.email_subject,
            enquiry.email_body
        )

        return {
            "message": "Follow-up email sent successfully",
            "recipient": enquiry.email
        }

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=f"Email sending failed: {str(e)}"
        )
