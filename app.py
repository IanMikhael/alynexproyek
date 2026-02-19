from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta, date
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
import json

app = Flask(__name__)
app.secret_key = 'alynex_secret_key'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///alynex_gadai.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# --- SISTEM LOGIN SETUP ---
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(100), nullable=False)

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

    def get_tanggal_jatuh_tempo(self):
        return self.tanggal_pinjaman + timedelta(days=30 * self.tempo_peminjaman_bulan)

    def get_total_pelunasan(self):
        jatuh_tempo = self.get_tanggal_jatuh_tempo()
        hari_ini = date.today()
        bunga_nominal = (self.bunga_persen / 100) * self.jumlah_pinjaman
        total = self.jumlah_pinjaman + bunga_nominal
        
        if self.status != 'Lunas' and hari_ini > jatuh_tempo:
            hari_telat = (hari_ini - jatuh_tempo).days
            denda_nominal = (self.denda_persen_per_hari / 100) * self.jumlah_pinjaman * hari_telat
            total += denda_nominal        
        return total

# --- ROUTES ---

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        if user and user.password == password:
            login_user(user)
            return redirect(url_for('dashboard'))
        else:
            flash('Username atau Password salah!')
    return render_template('login.html')

@app.route('/')
@login_required
def dashboard():
    filter_bulan = request.args.get('bulan', default=datetime.now().month, type=int)
    filter_tahun = request.args.get('tahun', default=datetime.now().year, type=int)
    
    hari_ini = date.today()
    all_data = Nasabah.query.all()
    
    data_tabel = [n for n in all_data if n.tanggal_pinjaman.month == filter_bulan and n.tanggal_pinjaman.year == filter_tahun]
    
    total_pinjaman = sum(n.jumlah_pinjaman for n in data_tabel if n.status != "Lunas")
    total_keuntungan = sum(((n.bunga_persen/100) * n.jumlah_pinjaman) for n in data_tabel)
    
    nasabah_telat = 0
    for n in data_tabel:
        if n.status != 'Lunas' and hari_ini > n.get_tanggal_jatuh_tempo():
            nasabah_telat += 1

    labels = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
    nasabah_per_bulan = [0] * 12
    untung_per_bulan = [0] * 12

    for n in all_data:
        if n.tanggal_pinjaman.year == filter_tahun:
            bulan_idx = n.tanggal_pinjaman.month - 1
            nasabah_per_bulan[bulan_idx] += 1
            untung_per_bulan[bulan_idx] += (n.bunga_persen / 100) * n.jumlah_pinjaman

    return render_template('index.html', 
                           data=data_tabel, 
                           total_pinjaman=total_pinjaman,
                           total_keuntungan=total_keuntungan,
                           nasabah_telat=nasabah_telat,
                           today=hari_ini,
                           filter_bulan=filter_bulan,
                           filter_tahun=filter_tahun,
                           graph_labels=json.dumps(labels),
                           graph_nasabah=json.dumps(nasabah_per_bulan),
                           graph_untung=json.dumps(untung_per_bulan))

@app.route('/tambah', methods=['POST'])
@login_required
def tambah():
    # 1. Ambil data tanggal dan tipe transaksi dari form
    tgl_str = request.form.get('tanggal_pinjaman')
    tgl_obj = datetime.strptime(tgl_str, '%Y-%m-%d').date()
    tipe_transaksi = request.form.get('tipe_transaksi') # 'baru' atau 'lama'

    # 2. Logika Tricky: Jika transaksi lama, status langsung 'Lunas'
    status_awal = "Belum Lunas"
    if tipe_transaksi == 'lama':
        status_awal = "Lunas"

    new_nasabah = Nasabah(
        nama=request.form.get('nama'),
        barang_jaminan=request.form.get('barang'),
        jumlah_pinjaman=float(request.form.get('pinjaman')),
        bunga_persen=float(request.form.get('bunga')),
        denda_persen_per_hari=float(request.form.get('denda')),
        tempo_peminjaman_bulan=int(request.form.get('tempo')), # Sekarang nerima input manual dari HTML
        tanggal_pinjaman=tgl_obj,
        status=status_awal, # Status ditentukan berdasarkan pilihan owner
        no_transaksi=f"TRX-{datetime.now().strftime('%y%m%d%H%M')}"
    )
    
    db.session.add(new_nasabah)
    db.session.commit()
    
    # Redirect kembali ke bulan & tahun data yang baru diinput
    return redirect(url_for('dashboard', bulan=tgl_obj.month, tahun=tgl_obj.year))

@app.route('/edit/<int:id>', methods=['POST'])
@login_required
def edit(id):
    n = Nasabah.query.get_or_404(id)
    n.nama = request.form.get('nama')
    n.barang_jaminan = request.form.get('barang')
    n.jumlah_pinjaman = float(request.form.get('pinjaman'))
    n.bunga_persen = float(request.form.get('bunga'))
    n.denda_persen_per_hari = float(request.form.get('denda'))
    n.tempo_peminjaman_bulan = int(request.form.get('tempo'))
    
    tgl_str = request.form.get('tanggal_pinjaman')
    n.tanggal_pinjaman = datetime.strptime(tgl_str, '%Y-%m-%d').date()
    
    db.session.commit()
    return redirect(url_for('dashboard', bulan=n.tanggal_pinjaman.month, tahun=n.tanggal_pinjaman.year))

@app.route('/hapus/<int:id>')
@login_required
def hapus(id):
    n = Nasabah.query.get_or_404(id)
    db.session.delete(n)
    db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/lunas/<int:id>')
@login_required
def set_lunas(id):
    n = Nasabah.query.get_or_404(id)
    n.status = "Lunas"
    db.session.commit()
    return redirect(url_for('dashboard'))

# --- FITUR KELOLA AKUN ---
@app.route('/users')
@login_required
def kelola_akun():
    semua_user = User.query.all()
    return render_template('users.html', users=semua_user, today=date.today())

@app.route('/tambah_user', methods=['POST'])
@login_required
def tambah_user():
    username = request.form.get('username')
    password = request.form.get('password')
    if not User.query.filter_by(username=username).first():
        new_user = User(username=username, password=password)
        db.session.add(new_user)
        db.session.commit()
        flash(f'Akun {username} berhasil dibuat!')
    else:
        flash('Username sudah ada!')
    return redirect(url_for('kelola_akun'))

@app.route('/edit_user/<int:id>', methods=['POST'])
@login_required
def edit_user(id):
    user = User.query.get_or_404(id)
    user.username = request.form.get('username')
    user.password = request.form.get('password')
    db.session.commit()
    flash('Akun berhasil diperbarui!')
    return redirect(url_for('kelola_akun'))

@app.route('/hapus_user/<int:id>')
@login_required
def hapus_user(id):
    user = User.query.get_or_404(id)
    if user.username != 'superadmin':
        db.session.delete(user)
        db.session.commit()
        flash('Akun berhasil dihapus!')
    else:
        flash('Superadmin tidak bisa dihapus!')
    return redirect(url_for('kelola_akun'))

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        if not User.query.filter_by(username='superadmin').first():
            admin_user = User(username='superadmin', password='hahahihi!')
            db.session.add(admin_user)
            db.session.commit()
    app.run(debug=True)