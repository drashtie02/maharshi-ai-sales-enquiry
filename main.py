import os
import json
import smtplib
from email.message import EmailMessage
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from dotenv import load_dotenv
from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from groq import Groq
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import (
    create_engine, Column, Integer, String, Text, DateTime, text, inspect
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session

# ---------------------------------------------------------
# 1. Configuration
# ---------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATABASE_URL = os.getenv("DATABASE_URL")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
RESEND_API_KEY = os.getenv("RESEND_API_KEY")
SENDER_EMAIL = os.getenv("SENDER_EMAIL")
SENDER_NAME = os.getenv("SENDER_NAME", "Maharshi Udyog Sales Team")
COMPANY_PHONE = os.getenv("COMPANY_PHONE", "")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is missing in .env")
if not GROQ_API_KEY:
    raise RuntimeError("GROQ_API_KEY is missing in .env")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
Base = declarative_base()
client = Groq(api_key=GROQ_API_KEY)
MODEL_NAME = "openai/gpt-oss-20b"

app = FastAPI(title="Maharshi Udyog - AI Sales Enquiry System")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------
# 2. Database model
# ---------------------------------------------------------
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

# Add columns to an existing enquiries table if they are missing.
# This preserves existing enquiry records.
def migrate_existing_table():
    inspector = inspect(engine)
    if "enquiries" not in inspector.get_table_names():
        return

    existing = {col["name"] for col in inspector.get_columns("enquiries")}
    additions = {
        "customer_name": "VARCHAR(150)",
        "company": "VARCHAR(200)",
        "email": "VARCHAR(255)",
        "country": "VARCHAR(100)",
        "mobile": "VARCHAR(30)",
        "required_machine": "TEXT",
        "category": "VARCHAR(50)",
        "priority": "VARCHAR(20)",
        "email_subject": "VARCHAR(255)",
        "email_body": "TEXT",
    }
    with engine.begin() as connection:
        for column_name, column_type in additions.items():
            if column_name not in existing:
                connection.execute(text(
                    f"ALTER TABLE enquiries ADD COLUMN {column_name} {column_type}"
                ))

migrate_existing_table()

# ---------------------------------------------------------
# 3. API models and database session
# ---------------------------------------------------------
class EnquiryCreate(BaseModel):
    customer_message: str = Field(min_length=5)
    source: str = "website"


class EnquiryUpdate(BaseModel):
    customer_message: str = Field(min_length=5)
    source: str = "website"


class ExtractedDetails(BaseModel):
    customer_name: str | None = None
    company: str | None = None
    email: str | None = None
    country: str | None = None
    mobile: str | None = None
    required_machine: str | None = None


class EnquiryResponse(BaseModel):
    id: int
    customer_message: str
    source: str
    customer_name: str | None = None
    company: str | None = None
    email: str | None = None
    country: str | None = None
    mobile: str | None = None
    required_machine: str | None = None
    category: str | None = None
    priority: str | None = None
    email_subject: str | None = None
    email_body: str | None = None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_enquiry_or_404(db: Session, enquiry_id: int):
    enquiry = db.query(Enquiry).filter(Enquiry.id == enquiry_id).first()
    if not enquiry:
        raise HTTPException(status_code=404, detail="Enquiry not found")
    return enquiry


# ---------------------------------------------------------
# 4. Groq structured JSON helper
# ---------------------------------------------------------
def ask_ai_json(system_prompt: str, user_prompt: str, schema_name: str, schema: dict):
    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": schema_name,
                "strict": True,
                "schema": schema,
            },
        },
        temperature=0,
    )
    content = response.choices[0].message.content
    if not content:
        raise ValueError("AI returned an empty response")
    return json.loads(content)


DETAILS_SCHEMA = {
    "type": "object",
    "properties": {
        "customer_name": {"type": ["string", "null"]},
        "company": {"type": ["string", "null"]},
        "email": {"type": ["string", "null"]},
        "country": {"type": ["string", "null"]},
        "mobile": {"type": ["string", "null"]},
        "required_machine": {"type": ["string", "null"]},
    },
    "required": [
        "customer_name", "company", "email", "country", "mobile",
        "required_machine"
    ],
    "additionalProperties": False,
}

def extract_customer_details(message: str) -> ExtractedDetails:
    data = ask_ai_json(
        "You extract customer details for Maharshi Udyog, a labelling and "
        "packaging machinery company. Extract only details explicitly supported "
        "by the enquiry. Never guess or invent information. Use null when missing.",
        message,
        "customer_details",
        DETAILS_SCHEMA,
    )
    return ExtractedDetails.model_validate(data)


def classify_enquiry(message: str) -> str:
    categories = [
        "New machine enquiry",
        "Spare parts enquiry",
        "Service enquiry",
        "General enquiry",
    ]
    schema = {
        "type": "object",
        "properties": {"category": {"type": "string", "enum": categories}},
        "required": ["category"],
        "additionalProperties": False,
    }
    data = ask_ai_json(
        "Classify the customer's actual intention. New machine enquiry means "
        "purchase of a new machine. Spare parts enquiry means replacement parts "
        "or accessories. Service enquiry means repair, maintenance, installation "
        "or technical support. General enquiry means general/company/product "
        "information. Do not classify only by keywords.",
        message,
        "enquiry_category",
        schema,
    )
    return data["category"]


def assign_priority(message: str, category: str) -> str:
    schema = {
        "type": "object",
        "properties": {
            "priority": {
                "type": "string",
                "enum": ["High", "Medium", "Low"],
            },
            "reason": {"type": "string"},
        },
        "required": ["priority", "reason"],
        "additionalProperties": False,
    }
    data = ask_ai_json(
        "Assign sales priority. High: production stopped, urgent breakdown, "
        "immediate repair/parts or a clearly urgent deadline. Medium: genuine "
        "purchase interest, quotation, specifications or non-urgent service/parts. "
        "Low: general information/catalogue/company enquiries. Do not invent urgency.",
        f"Category: {category}\nCustomer enquiry: {message}",
        "enquiry_priority",
        schema,
    )
    return data["priority"]


def generate_followup_email(enquiry: Enquiry):
    schema = {
        "type": "object",
        "properties": {
            "subject": {"type": "string"},
            "body": {"type": "string"},
        },
        "required": ["subject", "body"],
        "additionalProperties": False,
    }
    data = ask_ai_json(
        "Write a concise, polite, professional follow-up email for Maharshi Udyog, "
        "a labelling and packaging machinery company. Do not include greeting or "
        "signature; the application adds those. Acknowledge the actual enquiry. "
        "Never invent prices, discounts, availability, delivery dates or technical "
        "specifications. Do not mention AI or priority.",
        (
            f"Customer: {enquiry.customer_name}\nCompany: {enquiry.company}\n"
            f"Machine: {enquiry.required_machine}\nCategory: {enquiry.category}\n"
            f"Original enquiry: {enquiry.customer_message}"
        ),
        "followup_email",
        schema,
    )
    greeting = (
        f"Dear {enquiry.customer_name.strip()},"
        if enquiry.customer_name and enquiry.customer_name.strip()
        else "Hello,"
    )
    signature = (
        f"\n\nBest regards,\n{SENDER_NAME}\nMaharshi Udyog"
        + (f"\nPhone: {COMPANY_PHONE}" if COMPANY_PHONE else "")
        + (f"\nEmail: {SENDER_EMAIL}" if SENDER_EMAIL else "")
    )
    return data["subject"], f"{greeting}\n\n{data['body'].strip()}{signature}"


def process_enquiry(enquiry: Enquiry, db: Session):
    details = extract_customer_details(enquiry.customer_message)
    enquiry.customer_name = details.customer_name
    enquiry.company = details.company
    enquiry.email = details.email
    enquiry.country = details.country
    enquiry.mobile = details.mobile
    enquiry.required_machine = details.required_machine

    enquiry.category = classify_enquiry(enquiry.customer_message)
    enquiry.priority = assign_priority(
        enquiry.customer_message, enquiry.category
    )
    enquiry.email_subject, enquiry.email_body = generate_followup_email(enquiry)
    db.commit()
    db.refresh(enquiry)
    return enquiry


# ---------------------------------------------------------
# 5. Email sending via Resend HTTPS API
# ---------------------------------------------------------
def send_followup_email(recipient: str, subject: str, body: str):
    if not RESEND_API_KEY:
        raise ValueError("RESEND_API_KEY is missing in environment variables")
    if not SENDER_EMAIL:
        raise ValueError("SENDER_EMAIL is missing in environment variables")

    payload = json.dumps({
        "from": f"{SENDER_NAME} <{SENDER_EMAIL}>",
        "to": [recipient],
        "subject": subject,
        "text": body,
    }).encode("utf-8")

    request = Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "MaharshiUdyog/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=25) as response:
            result = json.loads(response.read().decode("utf-8"))
            return result
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Resend rejected the email: {detail}")
    except URLError as error:
        raise RuntimeError(f"Could not connect to email service: {error}")


# ---------------------------------------------------------
# 6. Routes
# ---------------------------------------------------------
@app.get("/")
def home():
    return {"message": "Maharshi Udyog AI Sales Enquiry System", "status": "running"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/db-check")
def db_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"database": "connected"}
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error))


@app.get("/dashboard")
def dashboard():
    return FileResponse(BASE_DIR / "index.html")


@app.post("/enquiries", response_model=EnquiryResponse)
def create_enquiry(payload: EnquiryCreate, db: Session = Depends(get_db)):
    if not payload.customer_message.strip():
        raise HTTPException(status_code=400, detail="Enquiry cannot be empty")

    enquiry = Enquiry(
        customer_message=payload.customer_message.strip(),
        source=payload.source.strip() or "website",
    )
    db.add(enquiry)
    db.commit()
    db.refresh(enquiry)

    try:
        process_enquiry(enquiry, db)
    except Exception as error:
        db.rollback()
        # The original enquiry remains saved so it can be retried.
        db.refresh(enquiry)
        raise HTTPException(
            status_code=502,
            detail={
                "message": "Enquiry was saved, but AI processing failed.",
                "enquiry_id": enquiry.id,
                "error": str(error),
            },
        )
    return enquiry


@app.get("/enquiries", response_model=list[EnquiryResponse])
def get_all_enquiries(db: Session = Depends(get_db)):
    return db.query(Enquiry).order_by(Enquiry.id.desc()).all()


@app.get("/enquiries/{enquiry_id}", response_model=EnquiryResponse)
def get_one_enquiry(enquiry_id: int, db: Session = Depends(get_db)):
    return get_enquiry_or_404(db, enquiry_id)


@app.put("/enquiries/{enquiry_id}", response_model=EnquiryResponse)
def update_enquiry(
    enquiry_id: int,
    payload: EnquiryUpdate,
    db: Session = Depends(get_db),
):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    enquiry.customer_message = payload.customer_message.strip()
    enquiry.source = payload.source.strip() or "website"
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
        process_enquiry(enquiry, db)
    except Exception as error:
        db.rollback()
        db.refresh(enquiry)
        raise HTTPException(
            status_code=502,
            detail={
                "message": "Enquiry updated, but AI processing failed.",
                "enquiry_id": enquiry.id,
                "error": str(error),
            },
        )
    return enquiry


@app.delete("/enquiries/{enquiry_id}")
def delete_enquiry(enquiry_id: int, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    db.delete(enquiry)
    db.commit()
    return {"message": "Enquiry deleted successfully", "id": enquiry_id}


@app.post("/enquiries/{enquiry_id}/extract", response_model=EnquiryResponse)
def retry_processing(enquiry_id: int, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    try:
        return process_enquiry(enquiry, db)
    except Exception as error:
        db.rollback()
        raise HTTPException(status_code=502, detail=f"AI processing failed: {error}")


@app.get("/enquiries/{enquiry_id}/email")
def get_enquiry_email(enquiry_id: int, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    return {
        "enquiry_id": enquiry.id,
        "recipient": enquiry.email,
        "subject": enquiry.email_subject,
        "body": enquiry.email_body,
    }


@app.post("/enquiries/{enquiry_id}/send-email")
def send_enquiry_email(enquiry_id: int, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    if not enquiry.email:
        raise HTTPException(status_code=400, detail="Customer email address was not found in the enquiry.")
    if not enquiry.email_subject or not enquiry.email_body:
        raise HTTPException(status_code=400, detail="Follow-up email has not been generated.")
    try:
        result = send_followup_email(
            enquiry.email, enquiry.email_subject, enquiry.email_body
        )
        return {
            "message": "Follow-up email sent successfully",
            "recipient": enquiry.email,
            "email_id": result.get("id"),
        }
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Email sending failed: {error}")
