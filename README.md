# FakturaLako

Flask web application for small businesses and hospitality venues to create, manage, and export PDF invoices and digital menus.

## Features
- User authentication & business profile management (PIB, registration number, address)
- Invoice creation with automatic calculations and ReportLab PDF export
- Digital menu builder with PDF generation
- Admin approval panel (`ADMIN_PASSWORD` configurable via environment variable)

## Setup
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```
