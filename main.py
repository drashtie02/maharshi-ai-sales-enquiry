import os
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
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
# Configuration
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
# Database models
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
    # Sales progress is updated manually by the salesperson.
    status = Column(String(30), nullable=False, default="New")
    email_subject = Column(String(255), nullable=True)
    email_body = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

class SupportEmail(Base):
    __tablename__ = "support_emails"

    id = Column(Integer, primary_key=True, index=True)
    sender_name = Column(String(150), nullable=True)
    sender_email = Column(String(255), nullable=True)
    subject = Column(String(255), nullable=False)
    body = Column(Text, nullable=False)
    category = Column(String(30), nullable=True)
    requirement = Column(Text, nullable=True)
    department = Column(String(50), nullable=True)
    priority = Column(String(20), nullable=True)
    urgent = Column(Integer, nullable=False, default=0)
    draft_subject = Column(String(255), nullable=True)
    draft_body = Column(Text, nullable=True)
    approval_status = Column(String(30), nullable=False, default="Pending Approval")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

Base.metadata.create_all(bind=engine)

# Keep existing enquiry databases compatible with the current model.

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
        "status": "VARCHAR(30) NOT NULL DEFAULT 'New'",
        "email_subject": "VARCHAR(255)",
        "email_body": "TEXT",
    }
    with engine.begin() as connection:
        for column_name, column_type in additions.items():
            if column_name not in existing:
                connection.execute(text(
                    f"ALTER TABLE enquiries ADD COLUMN {column_name} {column_type}"
                ))

        # Normalize legacy status values.
        connection.execute(text("""
            UPDATE enquiries
            SET status = 'New'
            WHERE status IS NULL
               OR status NOT IN ('New', 'Under Review', 'Contacted', 'Qualified', 'Closed')
        """))

migrate_existing_table()

# ---------------------------------------------------------
# Request models and database session
# ---------------------------------------------------------
class EnquiryCreate(BaseModel):
    customer_message: str = Field(min_length=5)
    source: str = "website"

class EnquiryUpdate(BaseModel):
    customer_message: str = Field(min_length=5)
    source: str = "website"

class EnquiryStatusUpdate(BaseModel):
    # Only these sales statuses can be selected from the dashboard.
    status: Literal["New", "Under Review", "Contacted", "Qualified", "Closed"]

class EnquiryPriorityUpdate(BaseModel):
    # AI chooses the initial priority; a salesperson can correct it when needed.
    priority: Literal["High", "Medium", "Low"]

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
    status: str = "New"
    email_subject: str | None = None
    email_body: str | None = None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class EmailCreate(BaseModel):
    sender_name: str | None = None
    sender_email: str | None = None
    subject: str = Field(min_length=2)
    body: str = Field(min_length=5)

class EmailDraftUpdate(BaseModel):
    draft_subject: str = Field(min_length=2)
    draft_body: str = Field(min_length=5)

class EmailApprovalUpdate(BaseModel):
    approval_status: Literal["Pending Approval", "Approved", "Rejected"]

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

def get_support_email_or_404(db: Session, email_id: int):
    item = db.query(SupportEmail).filter(SupportEmail.id == email_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Email not found")
    return item

# ---------------------------------------------------------
# AI helpers
# ---------------------------------------------------------
def ask_ai_json(
    system_prompt: str,
    user_prompt: str,
    schema_name: str | None = None,
    schema: dict | None = None,
):
    """Send a prompt to Groq and return its JSON response."""
    response_format = {"type": "json_object"}

    if schema_name and schema:
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": schema_name,
                "strict": True,
                "schema": schema,
            },
        }

    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format=response_format,
        temperature=0,
    )

    content = response.choices[0].message.content
    if not content:
        raise ValueError("Groq returned an empty response.")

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
# Email delivery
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
# Enquiry routes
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
        # Keep the original enquiry even if AI processing fails.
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

@app.patch("/enquiries/{enquiry_id}/status", response_model=EnquiryResponse)
def update_enquiry_status(
    enquiry_id: int,
    payload: EnquiryStatusUpdate,
    db: Session = Depends(get_db),
):
    # This endpoint changes only the sales status; it does not rerun AI processing.
    enquiry = get_enquiry_or_404(db, enquiry_id)
    enquiry.status = payload.status
    db.commit()
    db.refresh(enquiry)
    return enquiry

@app.patch("/enquiries/{enquiry_id}/priority", response_model=EnquiryResponse)
def update_enquiry_priority(
    enquiry_id: int,
    payload: EnquiryPriorityUpdate,
    db: Session = Depends(get_db),
):
    # Keep the AI-generated priority as the default, but allow a salesperson to correct it.
    # This only updates the priority field and does not rerun AI processing.
    enquiry = get_enquiry_or_404(db, enquiry_id)
    enquiry.priority = payload.priority
    db.commit()
    db.refresh(enquiry)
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

# ---------------------------------------------------------
# Task 4: Sales and service email automation
# ---------------------------------------------------------
TASK4_SAMPLE_EMAILS = [
    {
        "sender_name": "Amit Shah", "sender_email": "amit.shah@example.com",
        "subject": "Quotation required for labelling machine",
        "body": "Hello, we are planning to purchase a labelling machine for our packaging line. Please share available options and a quotation. Regards, Amit."
    },
    {
        "sender_name": "Neha Patel", "sender_email": "neha.patel@example.com",
        "subject": "Machine stopped during production - urgent",
        "body": "Our packaging machine stopped suddenly during today's production. The line is halted and this is affecting dispatch. Please arrange urgent technical support. Model: LM-200, Serial: MU20451."
    },
    {
        "sender_name": "Rakesh Mehta", "sender_email": "rakesh.mehta@example.com",
        "subject": "Spare belt required",
        "body": "We need a replacement conveyor belt for our machine. Please confirm the part number, availability and price. Machine model: LM-100."
    },
    {
        "sender_name": "Priya Nair", "sender_email": "priya.nair@example.com",
        "subject": "Invoice copy for order",
        "body": "Please send us the invoice copy for our recent purchase. Our accounts team needs it for bookkeeping. Order reference: PO-7781."
    },
    {
        "sender_name": "Kunal Desai", "sender_email": "kunal.desai@example.com",
        "subject": "Repeated label misalignment",
        "body": "Labels are not aligning properly and several packages are coming out incorrectly labelled. Please advise and arrange a service visit. Model: LM-200."
    },
    {
        "sender_name": "Sana Khan", "sender_email": "sana.khan@example.com",
        "subject": "Payment confirmation",
        "body": "We transferred the advance payment yesterday. Please confirm whether the payment has been received. Transaction reference: TXN-90442."
    },
    {
        "sender_name": "Vikram Joshi", "sender_email": "vikram.joshi@example.com",
        "subject": "Need sensor spare part",
        "body": "We require a replacement sensor for our labelling machine. Please help identify the correct part. Serial number: MU77821."
    },
    {
        "sender_name": "Meera Iyer", "sender_email": "meera.iyer@example.com",
        "subject": "Product catalogue and machine details",
        "body": "Please share your product catalogue, machine specifications and information about installation options. We are evaluating suppliers."
    },
    {
        "sender_name": "Arjun Rao", "sender_email": "arjun.rao@example.com",
        "subject": "URGENT: Electrical burning smell from machine",
        "body": "There is a burning smell near the machine's electrical panel and we have stopped operation. Please treat this as urgent and arrange immediate guidance. Model: LM-300."
    },
    {
        "sender_name": "Pooja Shah", "sender_email": "pooja.shah@example.com",
        "subject": "Outstanding balance clarification",
        "body": "Our statement shows an outstanding balance that does not match our records. Please share the account statement and clarify the pending amount. Customer code: C-1028."
    },
]

def process_support_email(item: SupportEmail, db: Session):
    system_prompt = """
You are an AI email triage assistant for Maharshi Udyog.

Return ONLY a valid JSON object with these exact fields:

{
    "category": "Sales",
    "requirement": "Short description of customer requirement",
    "urgent": false,
    "priority": "Medium",
    "draft_subject": "Email reply subject",
    "draft_body": "Professional email reply"
}

RULES:

1. Classify each email into exactly one category:
   - Sales
   - Service
   - Spare Parts
   - Accounts

2. Department mapping:
   - Sales = Sales Team
   - Service = Service Team
   - Spare Parts = Spare Parts Team
   - Accounts = Accounts Team

3. Understand the customer's requirement in one concise sentence.

4. Set urgent=true for:
   - Electrical or other safety risks.
   - Machine breakdown stopping production.
   - Severe technical complaints.
   - Explicit urgent requests with significant business impact.

5. Otherwise set urgent=false.

6. Priority must be:
   - High when urgent=true.
   - Medium or Low when urgent=false.

7. Generate a polite, professional and concise email reply.

8. Never invent:
   - Product prices.
   - Stock availability.
   - Delivery dates.
   - Warranty terms.
   - Technical diagnoses.
   - Payment confirmations.
   - Company policies.

9. For technical or safety complaints:
   - Acknowledge the problem.
   - If there is a safety risk, advise the customer to keep the machine stopped.
   - Explain that the Service Team will review the issue.

10. For quotation and product enquiries, route to Sales.

11. For replacement parts enquiries, route to Spare Parts.

12. For invoices and payment enquiries, route to Accounts.

13. These replies are drafts for human approval only.
    Never claim that an email has been sent.

IMPORTANT:
Return a valid JSON object only. Do not return any text outside JSON.
"""

    email_data = {
        "sender_name": item.sender_name,
        "sender_email": item.sender_email,
        "subject": item.subject,
        "body": item.body,
    }

    data = ask_ai_json(
        system_prompt,
        json.dumps(email_data),
    )

    category = str(data.get("category", "Sales")).strip().title()

    valid_categories = {
        "Sales",
        "Service",
        "Spare Parts",
        "Accounts",
    }

    if category not in valid_categories:
        category = "Sales"

    department_map = {
        "Sales": "Sales Team",
        "Service": "Service Team",
        "Spare Parts": "Spare Parts Team",
        "Accounts": "Accounts Team",
    }

    urgent_value = data.get("urgent", False)
    urgent = (
        urgent_value
        if isinstance(urgent_value, bool)
        else str(urgent_value).strip().lower() in {"true", "1", "yes"}
    )

    priority = (
        "High"
        if urgent
        else str(data.get("priority", "Medium")).strip().title()
    )

    if priority not in {"High", "Medium", "Low"}:
        priority = "Medium"

    item.category = category
    item.department = department_map[category]

    item.requirement = str(
        data.get(
            "requirement",
            "Customer requirement needs review."
        )
    )

    item.urgent = 1 if urgent else 0
    item.priority = priority

    item.draft_subject = str(
        data.get("draft_subject") or f"Re: {item.subject}"
    )

    item.draft_body = str(
        data.get("draft_body")
        or (
            "Thank you for contacting Maharshi Udyog. "
            "Our team will review your request and get back to you."
        )
    )

    item.approval_status = "Pending Approval"

    db.commit()
    db.refresh(item)

    return item

def email_item_dict(item: SupportEmail):
    return {
        "id": item.id, "sender_name": item.sender_name, "sender_email": item.sender_email,
        "subject": item.subject, "body": item.body, "category": item.category,
        "requirement": item.requirement, "department": item.department,
        "priority": item.priority, "urgent": bool(item.urgent),
        "draft_subject": item.draft_subject, "draft_body": item.draft_body,
        "approval_status": item.approval_status,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }

@app.get("/email-automation")
def email_automation_page():
    return FileResponse(BASE_DIR / "email_automation.html")

@app.get("/api/email-automation/samples")
def get_email_samples():
    return TASK4_SAMPLE_EMAILS

@app.post("/api/email-automation/load-samples")
def load_email_samples(db: Session = Depends(get_db)):
    # Load the ten assignment samples once; repeated clicks do not duplicate them.
    existing_subjects = {row[0] for row in db.query(SupportEmail.subject).all()}
    created = []
    for sample in TASK4_SAMPLE_EMAILS:
        if sample["subject"] not in existing_subjects:
            item = SupportEmail(**sample)
            db.add(item)
            db.flush()
            try:
                process_support_email(item, db)
                created.append(item.id)
            except Exception as error:
                db.rollback()
                raise HTTPException(status_code=502, detail=f"AI processing failed for sample '{sample['subject']}': {error}")
    return {"message": "Sample emails loaded and processed.", "created_ids": created}

@app.post("/api/email-automation/emails")
def create_support_email(payload: EmailCreate, db: Session = Depends(get_db)):
    item = SupportEmail(
        sender_name=payload.sender_name, sender_email=payload.sender_email,
        subject=payload.subject.strip(), body=payload.body.strip()
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    try:
        process_support_email(item, db)
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Email saved but AI processing failed: {error}")
    return email_item_dict(item)

@app.get("/api/email-automation/emails")
def list_support_emails(db: Session = Depends(get_db)):
    return [email_item_dict(x) for x in db.query(SupportEmail).order_by(SupportEmail.id.desc()).all()]

@app.post("/api/email-automation/emails/{email_id}/process")
def reprocess_support_email(email_id: int, db: Session = Depends(get_db)):
    item = get_support_email_or_404(db, email_id)
    try:
        return email_item_dict(process_support_email(item, db))
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"AI processing failed: {error}")

@app.put("/api/email-automation/emails/{email_id}/draft")
def update_support_email_draft(email_id: int, payload: EmailDraftUpdate, db: Session = Depends(get_db)):
    item = get_support_email_or_404(db, email_id)
    item.draft_subject = payload.draft_subject
    item.draft_body = payload.draft_body
    item.approval_status = "Pending Approval"
    db.commit()
    db.refresh(item)
    return email_item_dict(item)

@app.patch("/api/email-automation/emails/{email_id}/approval")
def update_support_email_approval(email_id: int, payload: EmailApprovalUpdate, db: Session = Depends(get_db)):
    item = get_support_email_or_404(db, email_id)
    item.approval_status = payload.approval_status
    db.commit()
    db.refresh(item)
    return email_item_dict(item)
