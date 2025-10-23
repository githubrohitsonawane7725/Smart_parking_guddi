from flask import Flask, render_template, request, redirect, url_for, flash, send_from_directory
from datetime import datetime
import os, uuid, math, qrcode

# ---------------- FIREBASE SETUP ----------------
import firebase_admin

from firebase_admin import credentials, firestore

# Path to your Firebase JSON key
cred = credentials.Certificate("parkingsystem-d9e3d-firebase-adminsdk-fbsvc-7f9751f717.json")
firebase_admin.initialize_app(cred)
db_firebase = firestore.client()

# ---------------- PATH SETUP ----------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
QR_DIR = os.path.join(BASE_DIR, "static", "qrcodes")
os.makedirs(QR_DIR, exist_ok=True)

# ---------------- FLASK APP CONFIG ----------------
app = Flask(__name__)
app.config['SECRET_KEY'] = 'change_this_secret'

# ---------------- FEE POLICY ----------------
FIRST_HOUR_RATE = 50.0
ADDITIONAL_HOUR_RATE = 25.0
TOTAL_SLOTS = 500


# ---------------- ROUTES ----------------
@app.route('/', strict_slashes=False)
def index():
    tickets = db_firebase.collection("parking_tickets").where("status", "==", "IN").stream()
    occupied = sum(1 for _ in tickets)
    free = max(TOTAL_SLOTS - occupied, 0)
    return render_template('index.html', free_slots=free, occupied=occupied, total_slots=TOTAL_SLOTS)


# ---------------- VEHICLE ENTRY ----------------
@app.route('/entry', methods=['GET', 'POST'], strict_slashes=False)
def entry():
    if request.method == 'POST':
        vehicle_no = request.form.get('vehicle_no', '').strip().upper()
        owner_name = request.form.get('owner_name', '').strip()
        vehicle_type = request.form.get('vehicle_type', '').strip()
        parking_hours = request.form.get('parking_hours', '').strip()

        if not vehicle_no or not owner_name or not vehicle_type or not parking_hours:
            flash("Please fill in all fields.", "danger")
            return redirect(url_for('entry'))

        ticket_id = str(uuid.uuid4())
        entry_time = datetime.now()

        ticket_data = {
            "ticket_id": ticket_id,
            "vehicle_no": vehicle_no,
            "owner_name": owner_name,
            "vehicle_type": vehicle_type,
            "parking_hours": parking_hours,
            "entry_time": entry_time.isoformat(),
            "status": "IN",
            "fee": 0.0,
            "exit_time": None
        }

        try:
            db_firebase.collection("parking_tickets").document(ticket_id).set(ticket_data)
        except Exception as e:
            flash("Error saving ticket to Firebase.", "danger")
            print("Firebase Error:", e)
            return redirect(url_for('entry'))

        # Generate QR code with extra details
        qr_content = (
            f"Ticket ID: {ticket_id}\n"
            f"Vehicle: {vehicle_no}\n"
            f"Owner: {owner_name}\n"
            f"Type: {vehicle_type}\n"
            f"Parking Hours: {parking_hours}\n"
            f"Entry: {entry_time.strftime('%Y-%m-%d %H:%M:%S')}"
        )
        qr_img = qrcode.make(qr_content)
        filename = f"{ticket_id}.png"
        qr_img.save(os.path.join(QR_DIR, filename))

        flash("Entry recorded. QR generated below.", "success")
        return render_template('entry.html', ticket=ticket_data, qr_filename=filename)

    return render_template('entry.html', ticket=None, qr_filename=None)


# ---------------- EXIT PAGE ----------------
@app.route('/exit', methods=['GET', 'POST'], strict_slashes=False)
def exit():
    if request.method == 'POST':
        ticket_id = request.form.get('ticket_id', '').strip()
        if not ticket_id:
            flash("No ticket ID provided", "danger")
            return redirect(url_for('exit'))

        ticket_ref = db_firebase.collection('parking_tickets').document(ticket_id)
        ticket_doc = ticket_ref.get()

        if not ticket_doc.exists:
            flash("Ticket not found", "danger")
            return redirect(url_for('exit'))

        ticket = ticket_doc.to_dict()
        if ticket['status'] == 'OUT':
            flash("This ticket is already exited", "info")
            return redirect(url_for('exit'))

        exit_time = datetime.now()
        entry_time = datetime.fromisoformat(ticket['entry_time'])
        duration = exit_time - entry_time
        total_minutes = int(duration.total_seconds() / 60)
        hours = total_minutes / 60.0
        fee = FIRST_HOUR_RATE if hours <= 1 else FIRST_HOUR_RATE + math.ceil(hours - 1) * ADDITIONAL_HOUR_RATE

        ticket_ref.update({
            'exit_time': exit_time.isoformat(),
            'status': 'OUT',
            'fee': fee
        })

        flash(f"Exit recorded. Duration: {total_minutes} min. Fee: ₹{fee:.2f}", "success")
        return render_template('exit.html', ticket=ticket, fee=fee)

    return render_template('exit.html', ticket=None, fee=None)


# ---------------- ADMIN PAGE WITH DATE FILTER ----------------
@app.route('/admin', methods=['GET', 'POST'], strict_slashes=False)
def admin():
    start_date = request.form.get('start_date')
    end_date = request.form.get('end_date')

    query = db_firebase.collection("parking_tickets")

    # Filter by date range if provided
    if start_date and end_date:
        try:
            start_dt = datetime.fromisoformat(start_date)
            end_dt = datetime.fromisoformat(end_date)
            query = query.where("entry_time", ">=", start_dt.isoformat()).where("entry_time", "<=", end_dt.isoformat())
        except ValueError:
            flash("Invalid date format. Please select valid dates.", "danger")

    tickets_stream = query.order_by("entry_time", direction=firestore.Query.DESCENDING).stream()
    tickets = [t.to_dict() for t in tickets_stream]

    total_revenue = sum(t.get('fee', 0) for t in tickets)
    occupied = sum(1 for t in tickets if t['status'] == 'IN')
    free = max(TOTAL_SLOTS - occupied, 0)

    return render_template(
        'submit.html',
        tickets=tickets,
        revenue=total_revenue,
        occupied=occupied,
        free=free,
        total_slots=TOTAL_SLOTS,
        start_date=start_date,
        end_date=end_date
    )


@app.route('/qrcode/<filename>', strict_slashes=False)
def qrcode_file(filename):
    return send_from_directory(QR_DIR, filename)


# ---------------- RUN ----------------
if __name__ == '__main__':
    app.run(debug=True)

