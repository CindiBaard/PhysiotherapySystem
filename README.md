# PhysioFlow — Clinical & Billing App

A Streamlit application for physiotherapy practices that consolidates:
1. **Patient Intake** (clinical history, red flags, POPIA media consent)
2. **SOAP Notes** (pre/post pain tracking, S/O/A/P, Home Exercise Program)
3. **Exercise Media & Progress** (uploads photos/videos directly to Google Drive)
4. **Appointments & Auto-Invoicing** (generates PDF invoices via `fpdf2` and emails them via SMTP)

## 1. Google Sheet Setup
Create a Google Sheet with **4 tabs** and these exact Row 1 headers:
- `Patients`: `patient_id`, `full_name`, `dob`, `phone`, `email`, `emergency_contact`, `medical_aid`, `medical_aid_no`, `chief_complaint`, `pain_score`, `aggravating_factors`, `easing_factors`, `mechanism_timeline`, `medical_history`, `red_flags`, `functional_goals`, `media_consent`, `date_added`
- `SOAP_Notes`: `note_id`, `patient_id`, `patient_name`, `session_date`, `subjective`, `objective`, `assessment`, `plan`, `home_exercise_notes`, `pain_pre`, `pain_post`
- `Appointments`: `appt_id`, `patient_id`, `patient_name`, `appt_date`, `appt_time`, `session_type`, `fee_zar`, `status`, `invoice_no`, `invoiced_at`
- `Media_Log`: `media_id`, `patient_id`, `patient_name`, `upload_date`, `exercise_name`, `file_name`, `file_path_or_url`, `notes`

Share both the **Google Sheet** and the target **Google Drive folder** as **Editor** with your service account's `client_email`.

## 2. Secrets Configuration
- Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` (git-ignored) for local runs.
- On **Streamlit Cloud**, paste the filled-in values into **App Settings -> Secrets**.

## 3. Run Locally
```bash
pip install -r requirements.txt
streamlit run physio_app.py
```
