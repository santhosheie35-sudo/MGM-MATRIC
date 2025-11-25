#!/usr/bin/env python3
"""
Generate daily attendance reports (CSV, Excel, HTML).
Usage:
  DATABASE_URL=postgresql://user:pw@host/db python generate_daily_report.py --date 2025-11-25 --class "10" --section "A" --out-dir reports --email to@example.com
Requires: pandas, sqlalchemy, jinja2
Optional for emailing: python built-ins (smtplib, email)
"""
import os
import argparse
from datetime import date as _date, datetime
import pandas as pd
from sqlalchemy import create_engine, text
from jinja2 import Environment, FileSystemLoader

# SQL to join students and attendance for a single date.
SQL_TEMPLATE = """
SELECT s.id AS student_id,
       s.roll_no,
       s.name,
       s.class AS class_name,
       s.section,
       COALESCE(a.status, 'not recorded') AS status,
       a.notes
FROM students s
LEFT JOIN attendance a
  ON a.student_id = s.id
  AND a.date = :report_date
WHERE (:class_filter IS NULL OR s.class = :class_filter)
  AND (:section_filter IS NULL OR s.section = :section_filter)
ORDER BY s.roll_no NULLS LAST, s.name;
"""

def build_engine(db_url):
    return create_engine(db_url)

def fetch_attendance(engine, report_date, class_filter=None, section_filter=None):
    with engine.connect() as conn:
        result = conn.execute(text(SQL_TEMPLATE), {
            "report_date": report_date,
            "class_filter": class_filter,
            "section_filter": section_filter
        })
        df = pd.DataFrame(result.fetchall(), columns=result.keys())
    return df

def save_files(df, out_dir, report_name_base):
    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, report_name_base + ".csv")
    xlsx_path = os.path.join(out_dir, report_name_base + ".xlsx")
    html_path = os.path.join(out_dir, report_name_base + ".html")

    df.to_csv(csv_path, index=False)
    df.to_excel(xlsx_path, index=False)

    return csv_path, xlsx_path, html_path

def render_html(df, template_path, html_path, metadata):
    env = Environment(loader=FileSystemLoader(os.path.dirname(template_path) or "."), autoescape=True)
    tpl = env.get_template(os.path.basename(template_path))
    rendered = tpl.render(rows=df.to_dict(orient="records"), metadata=metadata)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(rendered)

def send_email_with_attachments(smtp_host, smtp_port, smtp_user, smtp_pass, sender, recipients, subject, body, attachments):
    # Lightweight SMTP attach: uses standard library
    import smtplib
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(recipients) if isinstance(recipients, (list, tuple)) else recipients
    msg["Subject"] = subject
    msg.set_content(body)

    for path in attachments:
        with open(path, "rb") as f:
            data = f.read()
        import mimetypes
        ctype, encoding = mimetypes.guess_type(path)
        if ctype is None:
            ctype = "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=os.path.basename(path))

    with smtplib.SMTP(smtp_host, smtp_port or 587) as s:
        s.starttls()
        if smtp_user and smtp_pass:
            s.login(smtp_user, smtp_pass)
        s.send_message(msg)

def main():
    parser = argparse.ArgumentParser(description="Generate daily attendance report")
    parser.add_argument("--date", help="Report date YYYY-MM-DD (default today)")
    parser.add_argument("--class", dest="class_name", help="Class filter (e.g. 10)")
    parser.add_argument("--section", help="Section filter (e.g. A)")
    parser.add_argument("--out-dir", default="reports", help="Output directory")
    parser.add_argument("--template", default="templates/daily_report.html", help="HTML template path")
    parser.add_argument("--email", nargs="*", help="Email recipients (optional)")
    parser.add_argument("--smtp-host", help="SMTP host (optional)")
    parser.add_argument("--smtp-port", type=int, default=587, help="SMTP port")
    parser.add_argument("--smtp-user", help="SMTP username")
    parser.add_argument("--smtp-pass", help="SMTP password")
    parser.add_argument("--sender", default="no-reply@example.com", help="Sender email")
    args = parser.parse_args()

    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise SystemExit("Set DATABASE_URL environment variable (e.g. postgresql://user:pw@host/db)")

    report_date = args.date or _date.today().isoformat()
    engine = build_engine(db_url)

    df = fetch_attendance(engine, report_date, args.class_name, args.section)
    report_name_base = f"attendance_{report_date}"
    if args.class_name:
        report_name_base += f"_class{args.class_name}"
    if args.section:
        report_name_base += f"_sec{args.section}"

    csv_path, xlsx_path, html_path = save_files(df, args.out_dir, report_name_base)

    metadata = {
        "report_date": report_date,
        "class": args.class_name or "All",
        "section": args.section or "All",
        "generated_at": datetime.utcnow().isoformat() + "Z"
    }
    render_html(df, args.template, html_path, metadata)

    print("Saved:", csv_path, xlsx_path, html_path)

    if args.email:
        if not args.smtp_host:
            raise SystemExit("To email reports, provide --smtp-host, --smtp-user, and --smtp-pass (or set up relay).")
        send_email_with_attachments(
            smtp_host=args.smtp_host,
            smtp_port=args.smtp_port,
            smtp_user=args.smtp_user,
            smtp_pass=args.smtp_pass,
            sender=args.sender,
            recipients=args.email,
            subject=f"Attendance report {report_date}",
            body=f"Attached attendance report for {report_date}",
            attachments=[csv_path, xlsx_path, html_path]
        )
        print("Emailed report to:", args.email)

if __name__ == "__main__":
    main()