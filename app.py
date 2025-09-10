import os
import sqlite3
from datetime import datetime
from uuid import uuid4
from io import BytesIO

from flask import Flask, g, render_template, request, redirect, url_for, flash, session, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from openpyxl import Workbook

from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, Float, Text
from sqlalchemy import text
from sqlalchemy.engine import Engine

from dotenv import load_dotenv


DEFAULT_SQLITE_PATH = os.path.join(os.path.dirname(__file__), 'data.db')


# Load .env
load_dotenv()

def get_database_url() -> str:
	url = os.environ.get('DATABASE_URL')
	if url:
		return url
	return f"sqlite:///{DEFAULT_SQLITE_PATH}"


def create_app() -> Flask:
	app = Flask(__name__)
	app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'change-me')
	app.config['DATABASE_URL'] = get_database_url()

	# SQLAlchemy engine and metadata
	engine = create_engine(app.config['DATABASE_URL'], future=True)
	app.config['ENGINE'] = engine
	app.config['METADATA'] = define_metadata()

	@app.before_request
	def before_request():
		g.engine = app.config['ENGINE']
		g.meta = app.config['METADATA']
		g.conn = g.engine.connect()
		g.user = get_current_user()

	@app.teardown_request
	def teardown_request(exception):
		conn = g.pop('conn', None)
		if conn is not None:
			conn.close()

	ensure_db(app)

	register_routes(app)

	return app


def define_metadata() -> MetaData:
	metadata = MetaData()
	Table(
		'settings', metadata,
		Column('id', Integer, primary_key=True),
		Column('company_name', String, nullable=False),
		Column('company_phone', String),
		Column('company_address', String),
		Column('receipt_note', Text),
		Column('vehicles', Text),
	)
	Table(
		'users', metadata,
		Column('id', Integer, primary_key=True),
		Column('username', String, nullable=False, unique=True),
		Column('password_hash', Text, nullable=False),
		Column('role', String, nullable=False, default='agent'),
		Column('created_at', String, nullable=False),
	)
	Table(
		'commissions', metadata,
		Column('id', Integer, primary_key=True),
		Column('tracking_number', String, nullable=False, unique=True),
		Column('vehicle_number', String, nullable=False),
		Column('sender_name', String, nullable=False),
		Column('sender_phone', String, nullable=False),
		Column('recipient_name', String, nullable=False),
		Column('recipient_phone', String, nullable=False),
		Column('destination', String, nullable=False),
		Column('item_value', Float, nullable=False),
		Column('transport_price', Float, nullable=False),
		Column('status', String, nullable=False, default='enregistré'),
		Column('created_at', String, nullable=False),
	)
	return metadata


def ensure_db(app: Flask) -> None:
	engine: Engine = app.config['ENGINE']
	meta: MetaData = app.config['METADATA']
	# Create all tables if not exist
	with engine.begin() as conn:
		meta.create_all(conn)
		# Seed settings row
		conn.execute(text("""
			INSERT INTO settings(id, company_name, company_phone, company_address)
			VALUES (1, 'CONFIANCE EN DIEU', '', '')
			ON CONFLICT(id) DO NOTHING
		"""))
		# Migrations: ensure columns exist
		dialect = engine.dialect.name
		if dialect == 'sqlite':
			cols = conn.exec_driver_sql("PRAGMA table_info(users)").fetchall()
			names = [c[1] for c in cols]
			if 'role' not in names:
				conn.exec_driver_sql("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'agent'")
			c2 = conn.exec_driver_sql("PRAGMA table_info(commissions)").fetchall()
			n2 = [c[1] for c in c2]
			if 'status' not in n2:
				conn.exec_driver_sql("ALTER TABLE commissions ADD COLUMN status TEXT NOT NULL DEFAULT 'enregistré'")
			sc = conn.exec_driver_sql("PRAGMA table_info(settings)").fetchall()
			sn = [c[1] for c in sc]
			if 'receipt_note' not in sn:
				conn.exec_driver_sql("ALTER TABLE settings ADD COLUMN receipt_note TEXT")
			if 'vehicles' not in sn:
				conn.exec_driver_sql("ALTER TABLE settings ADD COLUMN vehicles TEXT")
		elif dialect in ('postgresql',):
			conn.execute(text("ALTER TABLE IF EXISTS users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'agent'"))
			conn.execute(text("ALTER TABLE IF EXISTS commissions ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'enregistré'"))
			conn.execute(text("ALTER TABLE IF EXISTS settings ADD COLUMN IF NOT EXISTS receipt_note TEXT"))
			conn.execute(text("ALTER TABLE IF EXISTS settings ADD COLUMN IF NOT EXISTS vehicles TEXT"))


def parse_vehicles(val: str):
	if not val:
		return []
	return [v.strip() for v in val.split(',') if v.strip()]


STATUS_OPTIONS = ['enregistré', 'en transit', 'arrivé', 'livré', 'annulé']


def login_required(view_func):
	def wrapped(*args, **kwargs):
		if not g.get('user'):
			flash('Veuillez vous connecter.', 'error')
			return redirect(url_for('login', next=request.path))
		return view_func(*args, **kwargs)
	wrapped.__name__ = view_func.__name__
	return wrapped


def admin_required(view_func):
	def wrapped(*args, **kwargs):
		if not g.get('user'):
			flash('Veuillez vous connecter.', 'error')
			return redirect(url_for('login', next=request.path))
		if g.user['role'] != 'admin':
			flash('Accès réservé à l\'administrateur.', 'error')
			return redirect(url_for('index'))
		return view_func(*args, **kwargs)
	wrapped.__name__ = view_func.__name__
	return wrapped


def get_current_user():
	user_id = session.get('user_id')
	if not user_id:
		return None
	row = g.conn.execute(text('SELECT id, username, role, created_at FROM users WHERE id = :id'), { 'id': user_id }).mappings().first()
	return row


def build_commissions_query_from_request():
	start_date = request.args.get('start_date', '')
	end_date = request.args.get('end_date', '')
	vehicle = request.args.get('vehicle', '')
	tracking = request.args.get('tracking', '')
	status = request.args.get('status', '')

	query = 'SELECT * FROM commissions WHERE 1=1'
	params = {}
	if start_date:
		query += ' AND DATE(created_at) >= DATE(:start_date)'
		params['start_date'] = start_date
	if end_date:
		query += ' AND DATE(created_at) <= DATE(:end_date)'
		params['end_date'] = end_date
	if vehicle:
		query += ' AND vehicle_number = :vehicle'
		params['vehicle'] = vehicle
	if tracking:
		query += ' AND tracking_number LIKE :tracking'
		params['tracking'] = f"%{tracking}%"
	if status:
		query += ' AND status = :status'
		params['status'] = status

	return query, params, { 'start_date': start_date, 'end_date': end_date, 'vehicle': vehicle, 'tracking': tracking, 'status': status }


def register_routes(app: Flask) -> None:
	@app.route('/')
	@login_required
	def index():
		query, params, filters = build_commissions_query_from_request()
		query += ' ORDER BY datetime(created_at) DESC LIMIT 500'
		rows = g.conn.execute(text(query), params).mappings().all()
		settings = g.conn.execute(text('SELECT * FROM settings WHERE id = 1')).mappings().first()
		vehicles = parse_vehicles(settings.get('vehicles')) if settings else []
		return render_template('list.html', commissions=rows, filters=filters, settings=settings, status_options=STATUS_OPTIONS, vehicles=vehicles)

	@app.route('/export.xlsx')
	@login_required
	def export_excel():
		query, params, _ = build_commissions_query_from_request()
		query += ' ORDER BY datetime(created_at) DESC'
		rows = g.conn.execute(text(query), params).mappings().all()

		wb = Workbook()
		ws = wb.active
		ws.title = 'Commissions'
		ws.append(['Date', 'N° suivi', 'Véhicule', 'Expéditeur', 'Tel Exp', 'Destinataire', 'Tel Dest', 'Destination', 'Valeur', 'Prix', 'Statut'])
		for c in rows:
			ws.append([
				c['created_at'], c['tracking_number'], c['vehicle_number'],
				c['sender_name'], c['sender_phone'], c['recipient_name'], c['recipient_phone'],
				c['destination'], c['item_value'], c['transport_price'], c.get('status', 'enregistré')
			])

		bio = BytesIO()
		wb.save(bio)
		bio.seek(0)
		filename = f"commissions_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
		return send_file(bio, as_attachment=True, download_name=filename, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

	@app.route('/new', methods=['GET', 'POST'])
	@login_required
	def new_commission():
		if request.method == 'POST':
			try:
				tracking_number = generate_tracking_number()
				vehicle_number = request.form['vehicle_number'].strip()
				sender_name = request.form['sender_name'].strip()
				sender_phone = request.form['sender_phone'].strip()
				recipient_name = request.form['recipient_name'].strip()
				recipient_phone = request.form['recipient_phone'].strip()
				destination = request.form['destination'].strip()
				item_value = float(request.form['item_value'])
				transport_price = float(request.form['transport_price'])
				created_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
				status = 'enregistré'

				g.conn.execute(text('''
					INSERT INTO commissions(
						tracking_number, vehicle_number, sender_name, sender_phone,
						recipient_name, recipient_phone, destination, item_value,
						transport_price, status, created_at
					) VALUES (:tracking_number, :vehicle_number, :sender_name, :sender_phone, :recipient_name, :recipient_phone, :destination, :item_value, :transport_price, :status, :created_at)
				'''), {
					'tracking_number': tracking_number,
					'vehicle_number': vehicle_number,
					'sender_name': sender_name,
					'sender_phone': sender_phone,
					'recipient_name': recipient_name,
					'recipient_phone': recipient_phone,
					'destination': destination,
					'item_value': item_value,
					'transport_price': transport_price,
					'status': status,
					'created_at': created_at
				})
				g.conn.commit()
				flash('Commission ajoutée avec succès', 'success')
				return redirect(url_for('receipt_by_tracking', tracking_number=tracking_number))
			except Exception as e:
				g.conn.rollback()
				flash(f'Erreur lors de la création: {e}', 'error')

		settings = g.conn.execute(text('SELECT * FROM settings WHERE id = 1')).mappings().first()
		vehicles = parse_vehicles(settings.get('vehicles')) if settings else []
		return render_template('new.html', settings=settings, vehicles=vehicles)

	@app.route('/commissions/<int:commission_id>/edit', methods=['GET', 'POST'])
	@login_required
	def edit_commission(commission_id: int):
		row = g.conn.execute(text('SELECT * FROM commissions WHERE id = :id'), { 'id': commission_id }).mappings().first()
		if not row:
			flash('Commission introuvable', 'error')
			return redirect(url_for('index'))
		if request.method == 'POST':
			try:
				vehicle_number = request.form['vehicle_number'].strip()
				sender_name = request.form['sender_name'].strip()
				sender_phone = request.form['sender_phone'].strip()
				recipient_name = request.form['recipient_name'].strip()
				recipient_phone = request.form['recipient_phone'].strip()
				destination = request.form['destination'].strip()
				item_value = float(request.form['item_value'])
				transport_price = float(request.form['transport_price'])
				status = request.form.get('status', row['status'])
				if status not in STATUS_OPTIONS:
					status = row['status']
				g.conn.execute(text('''
					UPDATE commissions SET
						vehicle_number = :vehicle_number,
						sender_name = :sender_name,
						sender_phone = :sender_phone,
						recipient_name = :recipient_name,
						recipient_phone = :recipient_phone,
						destination = :destination,
						item_value = :item_value,
						transport_price = :transport_price,
						status = :status
					WHERE id = :id
				'''), {
					'vehicle_number': vehicle_number,
					'sender_name': sender_name,
					'sender_phone': sender_phone,
					'recipient_name': recipient_name,
					'recipient_phone': recipient_phone,
					'destination': destination,
					'item_value': item_value,
					'transport_price': transport_price,
					'status': status,
					'id': commission_id
				})
				g.conn.commit()
				flash('Commission modifiée.', 'success')
				return redirect(url_for('index'))
			except Exception as e:
				g.conn.rollback()
				flash(f'Erreur lors de la modification: {e}', 'error')
		settings = g.conn.execute(text('SELECT * FROM settings WHERE id = 1')).mappings().first()
		vehicles = parse_vehicles(settings.get('vehicles')) if settings else []
		return render_template('edit.html', c=row, settings=settings, status_options=STATUS_OPTIONS, vehicles=vehicles)

	@app.route('/commissions/<int:commission_id>/status', methods=['POST'])
	@login_required
	def update_status(commission_id: int):
		new_status = request.form.get('status', 'enregistré')
		if new_status not in STATUS_OPTIONS:
			flash('Statut invalide.', 'error')
			return redirect(url_for('index'))
		g.conn.execute(text('UPDATE commissions SET status = :s WHERE id = :i'), { 's': new_status, 'i': commission_id })
		g.conn.commit()
		flash('Statut mis à jour.', 'success')
		return redirect(url_for('index', **{k:v for k,v in request.args.items()}))

	@app.route('/receipt/id/<int:commission_id>')
	@login_required
	def receipt_by_id(commission_id: int):
		row = g.conn.execute(text('SELECT * FROM commissions WHERE id = :id'), { 'id': commission_id }).mappings().first()
		if not row:
			flash('Commission introuvable', 'error')
			return redirect(url_for('index'))
		settings = g.conn.execute(text('SELECT * FROM settings WHERE id = 1')).mappings().first()
		return render_template('receipt.html', c=row, settings=settings)

	@app.route('/receipt/<tracking_number>')
	@login_required
	def receipt_by_tracking(tracking_number: str):
		row = g.conn.execute(text('SELECT * FROM commissions WHERE tracking_number = :t'), { 't': tracking_number }).mappings().first()
		if not row:
			flash('Commission introuvable', 'error')
			return redirect(url_for('index'))
		settings = g.conn.execute(text('SELECT * FROM settings WHERE id = 1')).mappings().first()
		return render_template('receipt.html', c=row, settings=settings)

	@app.route('/search')
	@login_required
	def search():
		tracking = request.args.get('tracking', '').strip()
		if not tracking:
			flash('Entrez un numéro de suivi', 'error')
			return redirect(url_for('index'))
		return redirect(url_for('receipt_by_tracking', tracking_number=tracking))

	@app.route('/settings', methods=['GET', 'POST'])
	@login_required
	def settings_page():
		if request.method == 'POST':
			company_name = request.form.get('company_name', '').strip()
			company_phone = request.form.get('company_phone', '').strip()
			company_address = request.form.get('company_address', '').strip()
			receipt_note = request.form.get('receipt_note', '').strip()
			vehicles_text = request.form.get('vehicles', '').strip()
			g.conn.execute(text('UPDATE settings SET company_name = :n, company_phone = :p, company_address = :a, receipt_note = :r, vehicles = :v WHERE id = 1'), {
				'n': company_name, 'p': company_phone, 'a': company_address, 'r': receipt_note, 'v': vehicles_text
			})
			g.conn.commit()
			flash('Paramètres enregistrés', 'success')
			return redirect(url_for('settings_page'))

		settings = g.conn.execute(text('SELECT * FROM settings WHERE id = 1')).mappings().first()
		return render_template('settings.html', settings=settings)

	@app.route('/admin/users')
	@admin_required
	def admin_users():
		users = g.conn.execute(text('SELECT id, username, role, created_at FROM users ORDER BY username ASC')).mappings().all()
		settings = g.conn.execute(text('SELECT * FROM settings WHERE id = 1')).mappings().first()
		return render_template('admin_users.html', users=users, settings=settings)

	@app.route('/admin/users/<int:user_id>/role', methods=['POST'])
	@admin_required
	def admin_change_role(user_id: int):
		new_role = request.form.get('role', 'agent')
		if new_role not in ('admin', 'agent'):
			flash('Rôle invalide.', 'error')
			return redirect(url_for('admin_users'))
		g.conn.execute(text('UPDATE users SET role = :r WHERE id = :i'), { 'r': new_role, 'i': user_id })
		g.conn.commit()
		flash('Rôle mis à jour.', 'success')
		return redirect(url_for('admin_users'))

	@app.route('/register', methods=['GET', 'POST'])
	def register():
		if request.method == 'POST':
			username = request.form.get('username', '').strip()
			password = request.form.get('password', '')
			confirm = request.form.get('confirm', '')

			if not username or not password:
				flash('Nom d\'utilisateur et mot de passe requis.', 'error')
				return render_template('register.html')
			if password != confirm:
				flash('Les mots de passe ne correspondent pas.', 'error')
				return render_template('register.html')

			try:
				count = g.conn.execute(text('SELECT COUNT(*) AS c FROM users')).scalar_one()
				role = 'admin' if count == 0 else 'agent'
				password_hash = generate_password_hash(password)
				g.conn.execute(text('INSERT INTO users(username, password_hash, role, created_at) VALUES (:u, :h, :r, :c)'), {
					'u': username, 'h': password_hash, 'r': role, 'c': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
				})
				g.conn.commit()
				flash('Compte créé. Vous pouvez vous connecter.', 'success')
				return redirect(url_for('login'))
			except Exception as e:
				g.conn.rollback()
				if 'UNIQUE' in str(e) or 'unique' in str(e):
					flash('Nom d\'utilisateur déjà utilisé.', 'error')
				else:
					flash(f'Erreur: {e}', 'error')

		return render_template('register.html')

	@app.route('/login', methods=['GET', 'POST'])
	def login():
		if request.method == 'POST':
			username = request.form.get('username', '').strip()
			password = request.form.get('password', '')
			row = g.conn.execute(text('SELECT * FROM users WHERE username = :u'), { 'u': username }).mappings().first()
			if not row or not check_password_hash(row['password_hash'], password):
				flash('Identifiants invalides.', 'error')
				return render_template('login.html')
			session['user_id'] = row['id']
			next_url = request.args.get('next') or url_for('index')
			return redirect(next_url)
		return render_template('login.html')

	@app.route('/logout')
	def logout():
		session.pop('user_id', None)
		flash('Déconnecté.', 'success')
		return redirect(url_for('login'))


app = create_app()

if __name__ == '__main__':
	app.run(host='0.0.0.0', port=5000, debug=True)
