# Maharshi Udyog – AI Sales Enquiry Management System

An AI-powered sales enquiry management system built to automate customer enquiry processing, customer detail extraction, enquiry classification, priority assignment, and follow-up email generation.

## Overview

The Maharshi Udyog AI Sales Enquiry Management System helps sales teams manage customer enquiries efficiently. It uses AI to understand incoming customer messages, extract relevant information, categorize enquiries, assign priorities, and generate professional follow-up emails.

## Features

- **Enquiry Management:** Create, view, update, and delete customer enquiries.
- **AI-Powered Information Extraction:** Extract customer name, company, email, country, mobile number, and required machine.
- **Enquiry Classification:** Automatically categorize enquiries into:
  - New Machine Enquiry
  - Spare Parts Enquiry
  - Service Enquiry
  - General Enquiry
- **Priority Assignment:** Automatically assign High, Medium, or Low priority.
- **AI Follow-Up Email Generation:** Generate professional email drafts based on enquiry details.
- **Email Integration:** Send generated follow-up emails to customers.
- **Dashboard:** View enquiry statistics and manage enquiries from a centralized interface.
- **Database Storage:** Store enquiry records in PostgreSQL.

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, FastAPI |
| AI Integration | Groq API |
| AI Model | GPT-OSS-20B |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Frontend | HTML, CSS, JavaScript |
| Email | Python SMTP |
| Server | Uvicorn |

## Project Structure

```text
maharshi-ai-sales-enquiry/
│
├── main.py
├── index.html
├── requirements.txt
├── .env
├── .gitignore
└── README.md
```

## Installation and Setup

### 1. Clone the repository

```bash
git clone https://github.com/YOUR_USERNAME/maharshi-ai-sales-enquiry.git
cd maharshi-ai-sales-enquiry
```

### 2. Create a virtual environment

```bash
python -m venv venv
```

Activate it on Windows:

```powershell
venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file in the project root:

```env
DATABASE_URL=postgresql+psycopg://USERNAME:PASSWORD@HOST:5432/DATABASE_NAME
GROQ_API_KEY=your_groq_api_key

SENDER_EMAIL=your_email@gmail.com
SENDER_PASSWORD=your_email_app_password
SENDER_NAME=Maharshi Udyog
COMPANY_PHONE=your_company_phone
```

Replace the placeholder values with your actual credentials. Never commit your `.env` file to GitHub.

### 5. Run the application

```bash
uvicorn main:app --reload
```

## Application URLs

After starting the application locally:

| Page | URL |
|---|---|
| Dashboard | http://127.0.0.1:8000/dashboard |
| API Documentation | http://127.0.0.1:8000/docs |
| Health Check | http://127.0.0.1:8000/health |
| Database Check | http://127.0.0.1:8000/db-check |

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| POST | `/enquiries` | Create and process an enquiry |
| GET | `/enquiries` | Retrieve all enquiries |
| GET | `/enquiries/{id}` | Retrieve an enquiry |
| PUT | `/enquiries/{id}` | Update an enquiry and reprocess it |
| DELETE | `/enquiries/{id}` | Delete an enquiry |
| POST | `/enquiries/{id}/extract` | Retry AI processing |
| GET | `/enquiries/{id}/email` | Retrieve generated follow-up email |
| POST | `/enquiries/{id}/send-email` | Send follow-up email |

## AI Processing Workflow

1. Customer submits an enquiry.
2. The original enquiry is stored in PostgreSQL.
3. Groq AI extracts customer and machine information.
4. The enquiry is classified into the appropriate category.
5. AI assigns a priority based on the customer's requirements.
6. A professional follow-up email is generated.
7. The processed information is saved in PostgreSQL.
8. The sales team can review the enquiry and send the follow-up email through the dashboard.

## Future Improvements

- Google Sheets and CRM integration.
- Automated follow-up reminders.
- Enquiry notifications for sales representatives.
- Advanced sales analytics and reporting.
- Automatic assignment of enquiries to sales representatives.

---

**Developed for Maharshi Udyog**

*AI-powered enquiry processing and sales management.*
