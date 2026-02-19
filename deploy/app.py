from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta, date
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from xhtml2pdf import pisa
from io import BytesIO
import json
import os
import logging

logging.basicConfig(level=logging.DEBUG) 

app = Flask(__name__)
app.secret_key = 'alynex_secret_key'

# --- KONFIGURASI DATABASE ---
basedir = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'alynex_gadai.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# --- SISTEM LOGIN SETUP ---
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- MODEL DATA NASABAH ---
class Nasabah(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    no_transaksi = db.Column(db.String(20))
    nama = db.Column(db.String(100), nullable=False)
    barang_jaminan = db.Column(db.String(200), nullable=False)
    jumlah_pinjaman = db.Column(db.Float, nullable=False)
    bunga_persen = db.Column(db.Float, default=10) 
    denda_persen_per_hari = db.Column(db.Float, default=1)
    tanggal_pinjaman = db.Column(db.Date, default=date.today)
    tempo_peminjaman_bulan = db.Column(db.Integer, default=1)
    status = db.Column(db.String(20), default="Belum Lunas") 
    porsi_tenor_awal = db.Column(db.Integer) 
    porsi_bunga_awal = db.Column(db.Float)

    def get_tanggal_jatuh_tempo(self):
        if self.tempo_peminjaman_bulan % 7 == 0:
            return self.tanggal_pinjaman + timedelta(days=self.tempo_peminjaman_bulan)
        else:
            return self.tanggal_pinjaman + timedelta(days=self.tempo_peminjaman_bulan * 30)

    def get_total_pelunasan(self):
        jatuh_tempo = self.get_tanggal_jatuh_tempo()
        hari_ini = date.today()
        bunga_nominal = (self.bunga_persen / 100) * self.jumlah_pinjaman
        total = self.jumlah_pinjaman + bunga_nominal
        if self.status != 'Lunas' and hari_ini > jatuh_tempo:
            hari_telat = (hari_ini - jatuh_tempo).days
            total += (self.denda_persen_per_hari / 100) * self.jumlah_pinjaman * hari_telat
        return total

# --- MODEL NOTIFIKASI ---
class Notifikasi(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    pesan = db.Column(db.String(255))
    is_read = db.Column(db.Boolean, default=False)
    tanggal = db.Column(db.DateTime, default=datetime.now)

# --- ROUTES ---

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username, password = request.form.get('username'), request.form.get('password')
        user = User.query.filter_by(username=username).first()
        if user and (check_password_hash(user.password, password) or user.password == password):
            login_user(user)
            return redirect(url_for('dashboard'))
        flash('Username atau Password salah!')
    return render_template('login.html')

@app.route('/')
@login_required
def dashboard():
    filter_bulan = request.args.get('bulan', type=int)
    filter_tahun = request.args.get('tahun', type=int)
    hari_ini = date.today()
    query = Nasabah.query.order_by(Nasabah.id.desc())

    if filter_bulan and filter_tahun:
        data_tabel = query.filter(
            db.extract('month', Nasabah.tanggal_pinjaman) == filter_bulan,
            db.extract('year', Nasabah.tanggal_pinjaman) == filter_tahun
        ).all()
    else:
        data_tabel = query.all()

    total_pinjaman = sum(n.jumlah_pinjaman for n in data_tabel if n.status != "Lunas")
    total_keuntungan = sum((n.bunga_persen / 100) * n.jumlah_pinjaman for n in data_tabel)

    tahun_grafik = filter_tahun if filter_tahun else hari_ini.year
    labels = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
    nasabah_per_bulan, untung_per_bulan = [0] * 12, [0] * 12
    for n in Nasabah.query.all():
        if n.tanggal_pinjaman.year == tahun_grafik:
            idx = n.tanggal_pinjaman.month - 1
            nasabah_per_bulan[idx] += 1
            untung_per_bulan[idx] += (n.bunga_persen / 100) * n.jumlah_pinjaman

    notifs = Notifikasi.query.order_by(Notifikasi.id.desc()).all()
    unread_count = Notifikasi.query.filter_by(is_read=False).count()

    return render_template('index.html', data=data_tabel, total_pinjaman=total_pinjaman, total_keuntungan=total_keuntungan,
                           today=hari_ini, filter_bulan=filter_bulan or hari_ini.month, filter_tahun=filter_tahun or hari_ini.year,
                           graph_labels=json.dumps(labels), graph_nasabah=json.dumps(nasabah_per_bulan), 
                           graph_untung=json.dumps(untung_per_bulan), notifs=notifs, unread_count=unread_count)

@app.route('/tambah', methods=['POST'])
@login_required
def tambah():
    tgl_obj = datetime.strptime(request.form.get('tanggal_pinjaman'), '%Y-%m-%d').date()
    tempo, bunga = int(request.form.get('tempo')), float(request.form.get('bunga'))
    new_n = Nasabah(
        nama=request.form.get('nama'), barang_jaminan=request.form.get('barang'),
        jumlah_pinjaman=float(request.form.get('pinjaman')), bunga_persen=bunga,
        denda_persen_per_hari=float(request.form.get('denda')), tempo_peminjaman_bulan=tempo,
        porsi_tenor_awal=tempo, porsi_bunga_awal=bunga, tanggal_pinjaman=tgl_obj,
        status="Lunas" if request.form.get('tipe_transaksi') == 'lama' else "Belum Lunas",
        no_transaksi=f"TRX-{datetime.now().strftime('%y%m%d%H%M')}"
    )
    db.session.add(new_n); db.session.commit()
    return redirect(url_for('dashboard', bulan=tgl_obj.month, tahun=tgl_obj.year))

@app.route('/edit/<int:id>', methods=['POST'])
@login_required
def edit(id):
    n = Nasabah.query.get_or_404(id)
    n.nama, n.barang_jaminan = request.form.get('nama'), request.form.get('barang')
    n.jumlah_pinjaman, n.bunga_persen = float(request.form.get('pinjaman')), float(request.form.get('bunga'))
    n.denda_persen_per_hari = float(request.form.get('denda'))
    tempo_val = request.form.get('tempo')
    if tempo_val:
        n.tempo_peminjaman_bulan = int(tempo_val)
        n.porsi_tenor_awal, n.porsi_bunga_awal = int(tempo_val), float(request.form.get('bunga'))
    n.tanggal_pinjaman = datetime.strptime(request.form.get('tanggal_pinjaman'), '%Y-%m-%d').date()
    db.session.commit()
    return redirect(url_for('dashboard', bulan=n.tanggal_pinjaman.month, tahun=n.tanggal_pinjaman.year))

@app.route('/perpanjang/<int:id>')
@login_required
def perpanjang(id):
    n = Nasabah.query.get_or_404(id)
    n.tempo_peminjaman_bulan += n.porsi_tenor_awal
    n.bunga_persen += n.porsi_bunga_awal
    pesan = f"Perpanjang Berhasil! {n.nama}: Tenor +{n.porsi_tenor_awal} unit, Bunga +{n.porsi_bunga_awal}%"
    db.session.add(Notifikasi(pesan=pesan))
    db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/read_all_notif')
@login_required
def read_all_notif():
    Notifikasi.query.filter_by(is_read=False).update({Notifikasi.is_read: True})
    db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/hapus_semua_notif')
@login_required
def hapus_semua_notif():
    Notifikasi.query.delete()
    db.session.commit()
    flash("Riwayat notifikasi berhasil dibersihkan!", "success")
    return redirect(url_for('dashboard'))

@app.route('/cetak_pdf', methods=['POST'])
@login_required
def cetak_pdf():
    # Ambil data filter
    bulan_awal = request.form.get('bulan_awal', type=int)
    bulan_akhir = request.form.get('bulan_akhir', type=int)
    tahun = request.form.get('tahun', type=int, default=date.today().year)
    
    # Ambil data gambar grafik dari Dashboard (Base64)
    chart_untung = request.form.get('chart_untung_data')
    chart_nasabah = request.form.get('chart_nasabah_data')

    query = Nasabah.query.filter(db.extract('year', Nasabah.tanggal_pinjaman) == tahun)
    if bulan_awal and bulan_akhir:
        data_pdf = query.filter(db.extract('month', Nasabah.tanggal_pinjaman).between(bulan_awal, bulan_akhir)).all()
    else:
        data_pdf = query.all()

    total_p = sum(n.jumlah_pinjaman for n in data_pdf if n.status != "Lunas")
    total_k = sum((n.bunga_persen / 100) * n.jumlah_pinjaman for n in data_pdf)

    html = render_template('pdf_template.html', data=data_pdf, total_p=total_p, total_k=total_k, 
                           awal=bulan_awal, akhir=bulan_akhir, tahun=tahun, today=date.today(),
                           chart_untung_url=chart_untung, chart_nasabah_url=chart_nasabah)
    
    dest = BytesIO()
    pisa.CreatePDF(BytesIO(html.encode("utf-8")), dest=dest)
    dest.seek(0)
    return send_file(dest, as_attachment=True, download_name=f"Laporan_Lengkap_{tahun}.pdf")

@app.route('/hapus/<int:id>')
@login_required
def hapus(id):
    n = Nasabah.query.get_or_404(id); db.session.delete(n); db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/lunas/<int:id>')
@login_required
def set_lunas(id):
    n = Nasabah.query.get_or_404(id); n.status = "Lunas"; db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/users')
@login_required
def kelola_akun():
    semua_user = User.query.all(); return render_template('users.html', users=semua_user, today=date.today())

@app.route('/tambah_user', methods=['POST'])
@login_required
def tambah_user():
    username, password = request.form.get('username'), request.form.get('password')
    if not User.query.filter_by(username=username).first():
        new_u = User(username=username, password=generate_password_hash(password, method='pbkdf2:sha256'))
        db.session.add(new_u); db.session.commit()
    return redirect(url_for('kelola_akun'))

# --- FIX: ROUTE EDIT USER (USERNAME & PASSWORD) ---
@app.route('/edit_user/<int:id>', methods=['POST'])
@login_required
def edit_user(id):
    user = User.query.get_or_404(id)
    new_username = request.form.get('username')
    new_password = request.form.get('password')

    if new_username:
        user.username = new_username
    if new_password:
        user.password = generate_password_hash(new_password, method='pbkdf2:sha256')
        
    db.session.commit()
    flash(f"Data user {user.username} berhasil diperbarui!", "success")
    return redirect(url_for('kelola_akun'))

# --- FIX: ROUTE HAPUS USER ---
@app.route('/hapus_user/<int:id>')
@login_required
def hapus_user(id):
    if current_user.id == id:
        flash("Tidak dapat menghapus akun yang sedang digunakan!", "danger")
        return redirect(url_for('kelola_akun'))
        
    user = User.query.get_or_404(id)
    db.session.delete(user)
    db.session.commit()
    flash("Akun berhasil dihapus!", "success")
    return redirect(url_for('kelola_akun'))

@app.route('/logout')
@login_required
def logout():
    logout_user(); return redirect(url_for('login'))

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        if not User.query.filter_by(username='superadmin').first():
            hashed_pw = generate_password_hash('hahahihi', method='pbkdf2:sha256')
            admin_user = User(username='superadmin', password=hashed_pw)
            db.session.add(admin_user)
            db.session.commit()
    app.run(debug=True)