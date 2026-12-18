# Maharshi Udyog – AI Sales Enquiry Management System

An AI-powered sales enquiry and email automation platform built using Python, FastAPI, PostgreSQL, and Groq AI.

## Features

### Task 1 – AI Sales Enquiry Management
- Create, view, update, and delete customer enquiries.
- Extract customer name, company, email, phone, country, and machine requirements.
- Automatically classify enquiries into New Machine, Spare Parts, Service, and General categories.
- Assign High, Medium, or Low priority.
- Generate professional follow-up email drafts.
- Update enquiry priority and sales status.
- Send follow-up emails through the Resend API.
- Dashboard with search, filters, and enquiry statistics.

### Task 4 – AI Email Automation
- Process incoming support emails using AI.
- Categorize emails into Sales, Service, Spare Parts, and Accounts.
- Identify the responsible department.
- Assign priority and identify urgent messages.
- Generate suggested email replies.
- Allow human review and approval of generated drafts.
- Load sample emails for testing.

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, FastAPI |
| AI | Groq API |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Frontend | HTML, CSS, JavaScript |
| Email Delivery | Resend API |
| Deployment | Render |

## Project Structure

```text
maharshi-ai-sales-enquiry/
├── main.py
├── index.html
├── requirements.txt
├── .gitignore
└── README.md
```

## Local Setup

### 1. Clone the repository

```bash
git clone https://github.com/drashtie02/maharshi-ai-sales-enquiry.git
cd maharshi-ai-sales-enquiry
```

### 2. Create and activate a virtual environment

```bash
python -m venv venv
```

Windows PowerShell:

```powershell
venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file in the project root.

Configure the following variables using your own credentials:

```env
DATABASE_URL=your_postgresql_connection_string
GROQ_API_KEY=your_groq_api_key
RESEND_API_KEY=your_resend_api_key
SENDER_EMAIL=your_verified_sender_email
SENDER_NAME=Maharshi Udyog
COMPANY_PHONE=your_company_phone
```

Never commit `.env` or expose API keys publicly.

### 5. Start the application

```bash
uvicorn main:app --reload
```

## Application URLs

| Page | Local URL |
|---|---|
| Sales Dashboard | http://127.0.0.1:8000/dashboard |
| Email Automation | http://127.0.0.1:8000/email-automation |
| API Documentation | http://127.0.0.1:8000/docs |
| Health Check | http://127.0.0.1:8000/health |
| Database Check | http://127.0.0.1:8000/db-check |

## Deployment

The application is deployed using Render with PostgreSQL.

Configure the required environment variables in the Render service dashboard. Install dependencies using `pip install -r requirements.txt`.

Use the following start command:

```bash
uvicorn main:app --host 0.0.0.0 --port $PORT
```

## Security

- Keep API keys and database credentials in environment variables.
- Do not commit `.env` files.
- Review generated email drafts before sending.
- Restrict production access and configure appropriate CORS settings.

---

Developed for Maharshi Udyog.