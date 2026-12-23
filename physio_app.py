import io
import smtplib
import uuid
from datetime import date, datetime
from email.message import EmailMessage

import pandas as pd
import streamlit as st
from fpdf import FPDF
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
from streamlit_gsheets import GSheetsConnection

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/drive.file"]

flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
creds = flow.run_local_server(port=0)

print("client_id:", creds.client_id)
print("client_secret:", creds.client_secret)
print("refresh_token:", creds.refresh_token)

# ─────────────────────────────────────────────
# CONFIG & AUTH
# ─────────────────────────────────────────────
st.set_page_config(page_title="PhysioFlow Clinical & Billing", page_icon="🩺", layout="wide")


def check_password():
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if not st.session_state.authenticated:
        st.title("🔒 PhysioFlow Login")
        pwd = st.text_input("Practice Password", type="password")
        if st.button("Login"):
            expected = st.secrets.get("APP_PASSWORD", "physio123")
            if pwd == expected:
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("Incorrect password.")
        st.stop()


check_password()

# Connect to Google Sheets
conn = st.connection("gsheets", type=GSheetsConnection)

sheet_id = "1H4egouiG5RYvwc_AmF3e3YimO0XkZJ4LE82meuFGJVQ"

def load_tab(tab_name: str, columns: list) -> pd.DataFrame:
    try:
        df = conn.read(worksheet=tab_name, ttl=0)
        if df is None or df.empty:
            return pd.DataFrame(columns=columns)
        return df
    except Exception:
        return pd.DataFrame(columns=columns)


def append_row(tab_name: str, columns: list, row_dict: dict):
    df = load_tab(tab_name, columns)
    new_df = pd.concat([df, pd.DataFrame([row_dict])], ignore_index=True)
    conn.update(worksheet=tab_name, data=new_df)


# ─────────────────────────────────────────────
# GOOGLE DRIVE UPLOAD HELPER
# ─────────────────────────────────────────────
def get_drive_service():
    creds_info = dict(st.secrets["connections"]["gsheets"])
    creds = service_account.Credentials.from_service_account_info(
        creds_info,
        scopes=["https://www.googleapis.com/auth/drive.file"],
    )
    return build("drive", "v3", credentials=creds)


def get_or_create_patient_folder(service, parent_folder_id: str, patient_id: str) -> str:
    query = (
        f"name = '{patient_id}' and mimeType = 'application/vnd.google-apps.folder' "
        f"and '{parent_folder_id}' in parents and trashed = false"
    )
    results = service.files().list(q=query, fields="files(id, name)", pageSize=1).execute()
    files = results.get("files", [])
    if files:
        return files[0]["id"]

    folder_meta = {
        "name": patient_id,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_folder_id],
    }
    folder = service.files().create(body=folder_meta, fields="id").execute()
    return folder["id"]


def upload_to_gdrive(file_bytes: bytes, file_name: str, mime_type: str, patient_id: str) -> str:
    service = get_drive_service()
    root_folder_id = st.secrets["GDRIVE_FOLDER_ID"]
    patient_folder_id = get_or_create_patient_folder(service, root_folder_id, patient_id)

    file_meta = {
        "name": file_name,
        "parents": [patient_folder_id],
    }
    media = MediaIoBaseUpload(io.BytesIO(file_bytes), mimetype=mime_type, resumable=True)
    uploaded = service.files().create(
        body=file_meta,
        media_body=media,
        fields="id, webViewLink",
    ).execute()
    return uploaded["webViewLink"]


# ─────────────────────────────────────────────
# AUTOMATIC SMTP INVOICE EMAILER
# ─────────────────────────────────────────────
def send_invoice_email(
    to_email: str,
    patient_name: str,
    invoice_no: str,
    appt_date: str,
    fee_zar: float,
    pdf_bytes: bytes,
) -> tuple[bool, str]:
    if not to_email or "@" not in str(to_email):
        return False, "No valid patient email address on file."

    cfg = st.secrets["smtp"]
    msg = EmailMessage()
    msg["Subject"] = f"Physiotherapy Invoice {invoice_no} - {appt_date}"
    msg["From"] = f"{cfg.get('from_name', 'Physiotherapy Practice')} <{cfg['username']}>"
    msg["To"] = to_email

    msg.set_content(
        f"Hi {patient_name},\n\n"
        f"Thank you for your session on {appt_date}.\n"
        f"Please find your invoice ({invoice_no}) for R {float(fee_zar):,.2f} attached.\n\n"
        f"Please use {invoice_no} as your EFT payment reference.\n\n"
        f"Warm regards,\n"
        f"{cfg.get('from_name', 'Physiotherapy Practice')}"
    )
    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=f"{invoice_no}.pdf",
    )

    try:
        with smtplib.SMTP(cfg["server"], int(cfg["port"])) as server:
            server.ehlo()
            server.starttls()
            server.login(cfg["username"], cfg["password"])
            server.send_message(msg)
        return True, f"Invoice emailed to {to_email}."
    except Exception as e:
        return False, f"Email failed: {e}"


# ─────────────────────────────────────────────
# PDF INVOICE GENERATOR
# ─────────────────────────────────────────────
def generate_invoice_pdf(
    invoice_no,
    patient_name,
    email,
    medical_aid,
    medical_aid_no,
    appt_date,
    appt_time,
    session_type,
    fee_zar,
):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, "PHYSIOTHERAPY TAX INVOICE", new_x="LMARGIN", new_y="NEXT", align="L")

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, "Practice Name: Your Physio Practice  |  PR No: 0000000", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Invoice No: {invoice_no}  |  Date Issued: {date.today().isoformat()}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 7, "Bill To:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 6, f"Patient: {patient_name}", new_x="LMARGIN", new_y="NEXT")
    if email:
        pdf.cell(0, 6, f"Email: {email}", new_x="LMARGIN", new_y="NEXT")
    if medical_aid:
        pdf.cell(0, 6, f"Medical Aid: {medical_aid} (No: {medical_aid_no})", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)

    # Table Header
    pdf.set_fill_color(230, 235, 240)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(35, 9, "Date", border=1, fill=True)
    pdf.cell(25, 9, "Time", border=1, fill=True)
    pdf.cell(90, 9, "Service Description", border=1, fill=True)
    pdf.cell(40, 9, "Amount (ZAR)", border=1, fill=True, align="R")
    pdf.ln()

    # Table Row
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(35, 9, str(appt_date), border=1)
    pdf.cell(25, 9, str(appt_time), border=1)
    pdf.cell(90, 9, str(session_type), border=1)
    pdf.cell(40, 9, f"R {float(fee_zar):,.2f}", border=1, align="R")
    pdf.ln(12)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(150, 9, "Total Due:", align="R")
    pdf.cell(40, 9, f"R {float(fee_zar):,.2f}", border=1, align="R")
    pdf.ln(14)

    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(
        0,
        5,
        "Payment terms: Due upon receipt / EFT. Please use the Invoice Number as your payment reference.",
    )

    return bytes(pdf.output())


# ─────────────────────────────────────────────
# COLUMN DEFINITIONS
# ─────────────────────────────────────────────
PATIENT_COLS = [
    "patient_id", "full_name", "dob", "phone", "email", "emergency_contact",
    "medical_aid", "medical_aid_no", "chief_complaint", "pain_score",
    "aggravating_factors", "easing_factors", "mechanism_timeline",
    "medical_history", "red_flags", "functional_goals", "media_consent", "date_added",
]
SOAP_COLS = [
    "note_id", "patient_id", "patient_name", "session_date", "subjective",
    "objective", "assessment", "plan", "home_exercise_notes", "pain_pre", "pain_post",
]
APPT_COLS = [
    "appt_id", "patient_id", "patient_name", "appt_date", "appt_time",
    "session_type", "fee_zar", "status", "invoice_no", "invoiced_at",
]
MEDIA_COLS = [
    "media_id", "patient_id", "patient_name", "upload_date",
    "exercise_name", "file_name", "file_path_or_url", "notes",
]

# ─────────────────────────────────────────────
# SIDEBAR NAVIGATION
# ─────────────────────────────────────────────
st.sidebar.title("🩺 PhysioFlow")
menu = st.sidebar.radio(
    "Navigate",
    ["1. Patient Intake", "2. SOAP Notes", "3. Exercise Media & Progress", "4. Appointments & Invoicing"],
)

patients_df = load_tab("Patients", PATIENT_COLS)
patient_options = (
    {f"{row['full_name']} ({row['patient_id']})": row for _, row in patients_df.iterrows()}
    if not patients_df.empty
    else {}
)

# ─────────────────────────────────────────────
# TAB 1: PATIENT INTAKE FORM
# ─────────────────────────────────────────────
if menu == "1. Patient Intake":
    st.header("📋 New Patient Intake Form")

    INTAKE_DEFAULTS = {
        "in_name": "", "in_phone": "", "in_email": "", "in_emergency": "",
        "in_med_aid": "", "in_med_no": "", "in_complaint": "", "in_pain": 5,
        "in_agg": "", "in_ease": "", "in_mech": "", "in_history": "",
        "in_goals": "", "in_consent": False,
    }
    for k, v in INTAKE_DEFAULTS.items():
        if k not in st.session_state:
            st.session_state[k] = v

    def clear_intake():
        for k, v in INTAKE_DEFAULTS.items():
            st.session_state[k] = v

    with st.form("intake_form"):
        c1, c2 = st.columns(2)
        with c1:
            full_name = st.text_input("Full Name *", key="in_name")
            dob = st.date_input("Date of Birth", value=date(1990, 1, 1))
            phone = st.text_input("Phone / WhatsApp", key="in_phone")
            email = st.text_input("Email Address", key="in_email")
        with c2:
            emergency = st.text_input("Emergency Contact (Name & Phone)", key="in_emergency")
            med_aid = st.text_input("Medical Aid (leave blank if cash)", key="in_med_aid")
            med_no = st.text_input("Medical Aid Number", key="in_med_no")
            pain_score = st.slider("Current Pain Score (0 = None, 10 = Severe)", 0, 10, key="in_pain")

        st.subheader("Clinical History")
        chief_complaint = st.text_area("Main Complaint (Location & Type of Pain/Stiffness)", key="in_complaint")
        col_a, col_b = st.columns(2)
        with col_a:
            aggravating = st.text_area("Aggravating Factors (what makes it worse?)", key="in_agg")
            mechanism = st.text_area("How & When Did It Start?", key="in_mech")
        with col_b:
            easing = st.text_area("Easing Factors (what gives relief?)", key="in_ease")
            history = st.text_area("Relevant Surgeries, Conditions & Medications", key="in_history")

        red_flags = st.multiselect(
            "Red Flag Screening (tick any that apply)",
            [
                "None", "Severe night pain", "Unexplained weight loss", "Fever / chills",
                "Numbness or tingling", "Sudden weakness", "Bowel/bladder changes",
            ],
        )
        goals = st.text_area("Functional Goals (what do you want to get back to doing?)", key="in_goals")
        consent = st.checkbox(
            "POPIA Consent: I consent to clinical records and optional exercise photos/videos being stored securely for my treatment.",
            key="in_consent",
        )

        b1, b2 = st.columns([1, 1])
        submitted = b1.form_submit_button("💾 Save Patient Intake", use_container_width=True)
        b2.form_submit_button("🧹 Clear Form", on_click=clear_intake, use_container_width=True)

        if submitted:
            if not full_name.strip() or not consent:
                st.error("Please enter the patient's Full Name and confirm POPIA Consent.")
            else:
                pid = f"PT-{uuid.uuid4().hex[:6].upper()}"
                append_row("Patients", PATIENT_COLS, {
                    "patient_id": pid,
                    "full_name": full_name.strip(),
                    "dob": str(dob),
                    "phone": phone,
                    "email": email,
                    "emergency_contact": emergency,
                    "medical_aid": med_aid,
                    "medical_aid_no": med_no,
                    "chief_complaint": chief_complaint,
                    "pain_score": pain_score,
                    "aggravating_factors": aggravating,
                    "easing_factors": easing,
                    "mechanism_timeline": mechanism,
                    "medical_history": history,
                    "red_flags": ", ".join(red_flags) if red_flags else "None",
                    "functional_goals": goals,
                    "media_consent": "Yes",
                    "date_added": date.today().isoformat(),
                })
                st.success(f"Patient saved! Assigned ID: **{pid}**")

# ─────────────────────────────────────────────
# TAB 2: SOAP NOTES
# ─────────────────────────────────────────────
elif menu == "2. SOAP Notes":
    st.header("📝 Session SOAP Note")
    if not patient_options:
        st.info("Add a patient in Tab 1 first.")
    else:
        selected_label = st.selectbox("Select Patient", list(patient_options.keys()))
        patient = patient_options[selected_label]

        with st.form("soap_form"):
            c1, c2, c3 = st.columns(3)
            session_date = c1.date_input("Session Date", value=date.today())
            pain_pre = c2.slider("Pain Pre-Session", 0, 10, 5)
            pain_post = c3.slider("Pain Post-Session", 0, 10, 3)

            subjective = st.text_area("S - Subjective (Client report, 24-48 hr reaction, adherence)")
            objective = st.text_area("O - Objective (ROM degrees, strength 0-5, special tests, palpation)")
            assessment = st.text_area("A - Assessment (Clinical reasoning, response to treatment)")
            plan = st.text_area("P - Plan (Manual therapy, load changes, next session focus)")
            hep = st.text_area("Home Exercise Program (HEP) given to patient")

            if st.form_submit_button("💾 Save SOAP Note"):
                append_row("SOAP_Notes", SOAP_COLS, {
                    "note_id": f"NOTE-{uuid.uuid4().hex[:6].upper()}",
                    "patient_id": patient["patient_id"],
                    "patient_name": patient["full_name"],
                    "session_date": str(session_date),
                    "subjective": subjective,
                    "objective": objective,
                    "assessment": assessment,
                    "plan": plan,
                    "home_exercise_notes": hep,
                    "pain_pre": pain_pre,
                    "pain_post": pain_post,
                })
                st.success("SOAP note saved to Google Sheets.")

        st.subheader("Previous SOAP Notes")
        soap_df = load_tab("SOAP_Notes", SOAP_COLS)
        if not soap_df.empty:
            p_notes = soap_df[soap_df["patient_id"] == patient["patient_id"]]
            st.dataframe(p_notes.sort_values("session_date", ascending=False), use_container_width=True)

# ─────────────────────────────────────────────
# TAB 3: EXERCISE MEDIA & PROGRESS (GOOGLE DRIVE)
# ─────────────────────────────────────────────
elif menu == "3. Exercise Media & Progress":
    st.header("📸 Exercise Photos & Video Progress Tracker")
    if not patient_options:
        st.info("Add a patient in Tab 1 first.")
    else:
        selected_label = st.selectbox("Select Patient", list(patient_options.keys()), key="media_pt")
        patient = patient_options[selected_label]
        pid = patient["patient_id"]

        with st.form("media_form"):
            exercise_name = st.text_input("Exercise / Movement Name (e.g., Single-leg squat)")
            notes = st.text_input("Form Notes / Progress Observation")
            uploaded_file = st.file_uploader(
                "Upload Photo or Video",
                type=["png", "jpg", "jpeg", "mp4", "mov", "webm"],
            )
            if st.form_submit_button("⬆️ Upload to Google Drive & Log"):
                if not uploaded_file:
                    st.error("Please choose a photo or video file.")
                else:
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    safe_name = f"{timestamp}_{uploaded_file.name}"
                    mime_type = uploaded_file.type or "application/octet-stream"

                    try:
                        with st.spinner("Uploading to Google Drive..."):
                            drive_url = upload_to_gdrive(
                                uploaded_file.getvalue(),
                                safe_name,
                                mime_type,
                                pid,
                            )

                        append_row("Media_Log", MEDIA_COLS, {
                            "media_id": f"MED-{uuid.uuid4().hex[:6].upper()}",
                            "patient_id": pid,
                            "patient_name": patient["full_name"],
                            "upload_date": date.today().isoformat(),
                            "exercise_name": exercise_name,
                            "file_name": safe_name,
                            "file_path_or_url": drive_url,
                            "notes": notes,
                        })
                        st.success(f"Uploaded to Google Drive! [Open file]({drive_url})")
                    except Exception as e:
                        st.error(f"Google Drive upload failed: {e}")

        st.subheader(f"Progress Gallery - {patient['full_name']}")
        media_df = load_tab("Media_Log", MEDIA_COLS)
        if not media_df.empty:
            p_media = media_df[media_df["patient_id"] == pid].sort_values("upload_date", ascending=False)
            for _, row in p_media.iterrows():
                with st.expander(f"{row['upload_date']} - {row['exercise_name']} ({row['notes']})"):
                    fpath = str(row["file_path_or_url"])
                    if fpath.startswith("http"):
                        st.markdown(f"[🔗 View {row['file_name']} in Google Drive]({fpath})")
                    else:
                        st.write(f"File path: `{fpath}`")

# ─────────────────────────────────────────────
# TAB 4: APPOINTMENTS & AUTO-INVOICING
# ─────────────────────────────────────────────
elif menu == "4. Appointments & Invoicing":
    st.header("📅 Appointments & Automated Invoicing")

    if not patient_options:
        st.info("Add a patient in Tab 1 first.")
    else:
        st.subheader("Schedule New Appointment")
        with st.form("appt_form"):
            selected_label = st.selectbox("Patient", list(patient_options.keys()), key="appt_pt")
            patient = patient_options[selected_label]
            c1, c2, c3, c4 = st.columns(4)
            appt_date = c1.date_input("Date", value=date.today())
            appt_time = c2.time_input("Time")
            session_type = c3.selectbox(
                "Session Type",
                ["Initial Assessment (60 min)", "Follow-Up Session (45 min)", "Dry Needling / Follow-Up (30 min)"],
            )
            fee_zar = c4.number_input("Fee (ZAR)", min_value=0.0, value=650.0, step=50.0)

            if st.form_submit_button("📅 Book Appointment"):
                append_row("Appointments", APPT_COLS, {
                    "appt_id": f"APT-{uuid.uuid4().hex[:6].upper()}",
                    "patient_id": patient["patient_id"],
                    "patient_name": patient["full_name"],
                    "appt_date": str(appt_date),
                    "appt_time": appt_time.strftime("%H:%M"),
                    "session_type": session_type,
                    "fee_zar": fee_zar,
                    "status": "Scheduled",
                    "invoice_no": "",
                    "invoiced_at": "",
                })
                st.success("Appointment booked.")

    st.divider()
    st.subheader("Scheduled Sessions - Complete & Invoice")
    appts_df = load_tab("Appointments", APPT_COLS)
    if appts_df.empty:
        st.info("No appointments yet.")
    else:
        scheduled = appts_df[appts_df["status"] == "Scheduled"]
        if scheduled.empty:
            st.success("All scheduled sessions have been invoiced.")
        else:
            for idx, row in scheduled.iterrows():
                c1, c2, c3 = st.columns([4, 2, 2])
                c1.write(f"**{row['appt_date']} {row['appt_time']}** - {row['patient_name']} | {row['session_type']}")
                c2.write(f"**R {float(row['fee_zar']):,.2f}**")
                if c3.button("Complete & Generate Invoice", key=f"inv_{row['appt_id']}"):
                    inv_no = f"INV-{datetime.now().strftime('%Y%m%d')}-{row['appt_id'][-4:]}"
                    pt_match = patients_df[patients_df["patient_id"] == row["patient_id"]]
                    email = pt_match.iloc[0]["email"] if not pt_match.empty else ""
                    med_aid = pt_match.iloc[0]["medical_aid"] if not pt_match.empty else ""
                    med_no = pt_match.iloc[0]["medical_aid_no"] if not pt_match.empty else ""

                    pdf_bytes = generate_invoice_pdf(
                        inv_no, row["patient_name"], email, med_aid, med_no,
                        row["appt_date"], row["appt_time"], row["session_type"], row["fee_zar"],
                    )

                    # Update sheet status
                    appts_df.loc[idx, "status"] = "Invoiced"
                    appts_df.loc[idx, "invoice_no"] = inv_no
                    appts_df.loc[idx, "invoiced_at"] = datetime.now().isoformat(timespec="minutes")
                    conn.update(worksheet="Appointments", data=appts_df)

                    emailed, email_msg = send_invoice_email(
                        to_email=email,
                        patient_name=row["patient_name"],
                        invoice_no=inv_no,
                        appt_date=str(row["appt_date"]),
                        fee_zar=float(row["fee_zar"]),
                        pdf_bytes=pdf_bytes,
                    )
                    if emailed:
                        st.success(f"Invoice **{inv_no}** generated and emailed! ({email_msg})")
                    else:
                        st.warning(f"Invoice **{inv_no}** generated, but not emailed: {email_msg}")

                    st.download_button(
                        label=f"⬇️ Download {inv_no}.pdf",
                        data=pdf_bytes,
                        file_name=f"{inv_no}.pdf",
                        mime="application/pdf",
                        key=f"dl_{inv_no}",
                    )

        st.subheader("All Appointments & Invoice History")
        st.dataframe(appts_df.sort_values("appt_date", ascending=False), use_container_width=True)
