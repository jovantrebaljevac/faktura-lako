import os
import io
import glob
from functools import wraps
from datetime import datetime, date

from flask import (Flask, render_template, redirect, url_for, request,
                   session, flash, send_file)
from flask_login import (LoginManager, login_user, logout_user,
                         login_required, current_user)
from werkzeug.security import generate_password_hash, check_password_hash

from models import db, User, Faktura, FakturaStavka, Meni, MeniKategorija, MeniStavka

# ReportLab
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import (SimpleDocTemplate, Table, TableStyle,
                                Paragraph, Spacer, HRFlowable)
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_RIGHT, TA_CENTER
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# ── App setup ────────────────────────────────────────────────────────────────

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-change-in-production')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///fakturalako.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['ADMIN_PASSWORD'] = os.environ.get('ADMIN_PASSWORD', 'admin123')

GENERATED_PDFS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'generated_pdfs')
os.makedirs(GENERATED_PDFS_DIR, exist_ok=True)

db.init_app(app)

login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Molimo prijavite se da biste pristupili ovoj stranici.'
login_manager.login_message_category = 'info'


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ── PDF font setup ────────────────────────────────────────────────────────────

def _setup_fonts():
    """Try to register a Unicode TTF font for full Serbian glyph support."""
    candidates = [
        # Linux / common
        ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
         '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
        ('/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf',
         '/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf'),
        # macOS — Office install
        ('/Library/Fonts/Arial.ttf', '/Library/Fonts/Arial Bold.ttf'),
        # Windows
        ('C:/Windows/Fonts/arial.ttf', 'C:/Windows/Fonts/arialbd.ttf'),
    ]
    # Also search user font dirs dynamically
    for pattern in [
        os.path.expanduser('~/Library/Fonts/DejaVuSans.ttf'),
        '/Library/Fonts/DejaVuSans.ttf',
    ]:
        found = glob.glob(pattern)
        if found:
            candidates.insert(0, (found[0], None))

    for reg, bold in candidates:
        if os.path.exists(reg):
            try:
                pdfmetrics.registerFont(TTFont('FL_Reg', reg))
                bold_path = bold if bold and os.path.exists(bold) else reg
                pdfmetrics.registerFont(TTFont('FL_Bold', bold_path))
                return 'FL_Reg', 'FL_Bold'
            except Exception:
                pass
    return 'Helvetica', 'Helvetica-Bold'


PDF_F, PDF_FB = _setup_fonts()


def _safe(text: str) -> str:
    """Substitute unsupported Serbian Latin chars when falling back to Helvetica."""
    if text is None:
        return ''
    text = str(text)
    if PDF_F == 'Helvetica':
        for k, v in {'ć': 'c', 'Ć': 'C', 'č': 'c', 'Č': 'C',
                     'đ': 'dj', 'Đ': 'Dj'}.items():
            text = text.replace(k, v)
    return text


# ── PDF helpers ───────────────────────────────────────────────────────────────

ACCENT = colors.HexColor('#1a3a5c')
LGRAY = colors.HexColor('#f4f6f8')
MGRAY = colors.HexColor('#cccccc')
WHITE = colors.white


def _ps(name, font=None, size=9, bold=False, align=TA_LEFT, color=None,
        space_before=0, space_after=0):
    return ParagraphStyle(
        name,
        fontName=font or (PDF_FB if bold else PDF_F),
        fontSize=size,
        textColor=color or colors.HexColor('#1a1a1a'),
        alignment=align,
        spaceBefore=space_before,
        spaceAfter=space_after,
        leading=size * 1.3,
    )


# ── Faktura PDF ───────────────────────────────────────────────────────────────

def _lbl(text):
    """Gray label cell for the client info grid."""
    return Paragraph(_safe(text), _ps('lbl', bold=True, size=8,
                                      color=colors.HexColor('#444444')))

def _val(text, bold=False, size=9):
    """Value cell for the client info grid."""
    return Paragraph(_safe(str(text)), _ps('val', bold=bold, size=size))


def generate_faktura_pdf(faktura: Faktura) -> io.BytesIO:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            leftMargin=20*mm, rightMargin=20*mm,
                            topMargin=18*mm, bottomMargin=18*mm)
    u = faktura.user
    story = []
    DGRAY = colors.HexColor('#444444')
    CELLBG = colors.HexColor('#f0f3f7')

    # ── 1. Header: company name left, details right ───────────────────────────
    right_lines = [
        Paragraph(_safe(u.firma), _ps('rh', bold=True, size=13, align=TA_RIGHT, color=ACCENT)),
        Paragraph(_safe(u.adresa), _ps('ra', size=8, align=TA_RIGHT, color=DGRAY)),
    ]
    if u.telefon:
        right_lines.append(Paragraph(f'Tel: {_safe(u.telefon)}',
                                     _ps('rt', size=8, align=TA_RIGHT, color=DGRAY)))
    right_lines.append(Paragraph(_safe(u.email),
                                 _ps('re', size=8, align=TA_RIGHT, color=DGRAY)))
    right_lines.append(Paragraph(f'PIB: {_safe(u.pib)}',
                                 _ps('rp', size=8, align=TA_RIGHT, color=DGRAY)))
    if u.maticni_broj:
        right_lines.append(Paragraph(f'Maticni br.: {_safe(u.maticni_broj)}',
                                     _ps('rm', size=8, align=TA_RIGHT, color=DGRAY)))
    if u.tekuci_racun:
        right_lines.append(Paragraph(f'Tekuci racun: {_safe(u.tekuci_racun)}',
                                     _ps('rr', size=8, align=TA_RIGHT, color=DGRAY)))

    from reportlab.platypus import KeepInFrame
    right_block = [[''.join(['']) for _ in right_lines]]  # placeholder

    hdr_data = [[
        Paragraph(_safe(u.firma),
                  _ps('cn', bold=True, size=22, color=ACCENT)),
        '\n'.join([]),  # placeholder
    ]]

    # Build right column as nested table
    right_rows = [[line] for line in right_lines]
    right_tbl = Table(right_rows, colWidths=[75*mm])
    right_tbl.setStyle(TableStyle([
        ('TOPPADDING', (0, 0), (-1, -1), 1),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))

    hdr = [[
        Paragraph(_safe(u.firma), _ps('hfirma', bold=True, size=20, color=ACCENT)),
        right_tbl,
    ]]
    ht = Table(hdr, colWidths=[95*mm, 75*mm])
    ht.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(ht)
    story.append(HRFlowable(width='100%', thickness=1.5, color=ACCENT,
                            spaceAfter=4*mm, spaceBefore=4*mm))

    # ── 2. Invoice number prominent box ───────────────────────────────────────
    num_box = [[
        Paragraph('FAKTURA BROJ:', _ps('nbl', bold=True, size=12, align=TA_CENTER, color=DGRAY)),
        Paragraph(_safe(faktura.broj_fakture),
                  _ps('nbv', bold=True, size=16, align=TA_CENTER, color=ACCENT)),
    ]]
    nbt = Table(num_box, colWidths=[110*mm, 60*mm])
    nbt.setStyle(TableStyle([
        ('BOX',          (0, 0), (-1, -1), 1,   ACCENT),
        ('LINEBEFORE',   (1, 0), (1, 0),   1,   ACCENT),
        ('BACKGROUND',   (0, 0), (0, 0),   LGRAY),
        ('BACKGROUND',   (1, 0), (1, 0),   WHITE),
        ('TOPPADDING',   (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 8),
        ('VALIGN',       (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    story.append(nbt)
    story.append(Spacer(1, 3*mm))

    # ── 3. Client info grid ────────────────────────────────────────────────────
    # colWidths: label | value | label | value
    CW = [28*mm, 57*mm, 32*mm, 53*mm]

    def _cval(text, bold=False):
        return Paragraph(_safe(str(text)) if text else '/',
                         _ps('cv', bold=bold, size=9))

    client_grid = [
        [_lbl('Kupac:'),       _cval(faktura.klijent_ime, bold=True),
         _lbl('Datum:'),       _cval(faktura.datum.strftime('%d.%m.%Y.'), bold=True)],
        [_lbl('Adresa:'),      _cval(faktura.klijent_adresa),
         _lbl('Rok placanja:'),_cval(faktura.rok_placanja)],
        [_lbl('PIB:'),         _cval(faktura.klijent_pib),
         _lbl('Nac.placanja:'),_cval(faktura.nacin_placanja)],
        [_lbl('Maticni br.:'), _cval(faktura.klijent_maticni),
         _lbl('Racun izradio:'),_cval(u.ime)],
    ]
    cgt = Table(client_grid, colWidths=CW)
    cgt.setStyle(TableStyle([
        ('BOX',          (0, 0), (-1, -1), 0.5, MGRAY),
        ('INNERGRID',    (0, 0), (-1, -1), 0.5, MGRAY),
        ('BACKGROUND',   (0, 0), (0, -1), CELLBG),
        ('BACKGROUND',   (2, 0), (2, -1), CELLBG),
        ('TOPPADDING',   (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 4),
        ('LEFTPADDING',  (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('VALIGN',       (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    story.append(cgt)
    story.append(Spacer(1, 4*mm))

    # ── 4. Items table ─────────────────────────────────────────────────────────
    has_sifra = any(s.sifra for s in faktura.stavke)
    if has_sifra:
        col_w = [8*mm, 20*mm, 66*mm, 18*mm, 14*mm, 22*mm, 22*mm]
    else:
        col_w = [8*mm, 86*mm, 18*mm, 14*mm, 24*mm, 20*mm]

    def hcell(text):
        return Paragraph(text, _ps('ih', bold=True, size=8, color=WHITE, align=TA_CENTER))

    if has_sifra:
        header_row = [hcell('Rb'), hcell('Sifra'), hcell('Naziv'),
                      hcell('Kol.'), hcell('JM'), hcell('Cena/JM'), hcell('Ukupno')]
    else:
        header_row = [hcell('Rb'), hcell('Naziv'),
                      hcell('Kol.'), hcell('JM'), hcell('Cena/JM'), hcell('Ukupno')]

    rows = [header_row]
    for i, s in enumerate(faktura.stavke):
        kol = str(int(s.kolicina)) if s.kolicina == int(s.kolicina) else f'{s.kolicina:.2f}'
        num_p = Paragraph(str(i + 1), _ps('rb', size=9, align=TA_CENTER))
        if has_sifra:
            rows.append([
                num_p,
                Paragraph(_safe(s.sifra or ''), _ps('si', size=8, align=TA_CENTER)),
                Paragraph(_safe(s.naziv), _ps('nm', size=9)),
                Paragraph(kol, _ps('kl', size=9, align=TA_RIGHT)),
                Paragraph(_safe(s.jm or 'kom'), _ps('jm', size=9, align=TA_CENTER)),
                Paragraph(f'{s.cena:,.2f}', _ps('ce', size=9, align=TA_RIGHT)),
                Paragraph(f'{s.ukupno:,.2f}', _ps('uk', size=9, align=TA_RIGHT)),
            ])
        else:
            rows.append([
                num_p,
                Paragraph(_safe(s.naziv), _ps('nm2', size=9)),
                Paragraph(kol, _ps('kl2', size=9, align=TA_RIGHT)),
                Paragraph(_safe(s.jm or 'kom'), _ps('jm2', size=9, align=TA_CENTER)),
                Paragraph(f'{s.cena:,.2f}', _ps('ce2', size=9, align=TA_RIGHT)),
                Paragraph(f'{s.ukupno:,.2f}', _ps('uk2', size=9, align=TA_RIGHT)),
            ])

    its = [
        ('BACKGROUND',   (0, 0), (-1, 0), ACCENT),
        ('INNERGRID',    (0, 0), (-1, -1), 0.4, MGRAY),
        ('BOX',          (0, 0), (-1, -1), 0.5, MGRAY),
        ('TOPPADDING',   (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 5),
        ('LEFTPADDING',  (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('VALIGN',       (0, 0), (-1, -1), 'MIDDLE'),
    ]
    for i in range(1, len(rows)):
        its.append(('BACKGROUND', (0, i), (-1, i), WHITE if i % 2 == 1 else LGRAY))

    it = Table(rows, colWidths=col_w)
    it.setStyle(TableStyle(its))
    story.append(it)
    story.append(Spacer(1, 4*mm))

    # ── 5. Totals — bordered box right-aligned ─────────────────────────────────
    tot_inner = [
        [Paragraph('Ukupno bez PDV:', _ps('tl', size=9, align=TA_RIGHT)),
         Paragraph(f'{faktura.ukupno_bez_pdv:,.2f} RSD', _ps('tv', size=9, align=TA_RIGHT))],
        [Paragraph('PDV (20%):', _ps('tl2', size=9, align=TA_RIGHT)),
         Paragraph(f'{faktura.pdv:,.2f} RSD', _ps('tv2', size=9, align=TA_RIGHT))],
        [Paragraph('<b>UKUPNO ZA NAPLATU:</b>',
                   _ps('tb', bold=True, size=10, align=TA_RIGHT, color=ACCENT)),
         Paragraph(f'<b>{faktura.ukupno_sa_pdv:,.2f} RSD</b>',
                   _ps('tbv', bold=True, size=10, align=TA_RIGHT, color=ACCENT))],
    ]
    ti = Table(tot_inner, colWidths=[58*mm, 42*mm])
    ti.setStyle(TableStyle([
        ('BOX',          (0, 0), (-1, -1), 1,   ACCENT),
        ('INNERGRID',    (0, 0), (-1, -1), 0.4, MGRAY),
        ('LINEABOVE',    (0, 2), (-1, 2),  1,   ACCENT),
        ('BACKGROUND',   (0, 2), (-1, 2),  LGRAY),
        ('TOPPADDING',   (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 5),
        ('LEFTPADDING',  (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('VALIGN',       (0, 0), (-1, -1), 'MIDDLE'),
    ]))

    tot_outer = [['', ti]]
    to = Table(tot_outer, colWidths=[70*mm, 100*mm])
    to.setStyle(TableStyle([
        ('VALIGN',       (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING',  (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING',   (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 0),
    ]))
    story.append(to)

    # ── 6. Footer: napomena | M.P. | Primio ───────────────────────────────────
    story.append(Spacer(1, 10*mm))

    napomena_text = _safe(faktura.napomena) if faktura.napomena else \
        'Dokument je validan bez pecata i potpisa.'

    nap_box = [[Paragraph(f'Napomena: {napomena_text}',
                          _ps('np', size=8, color=DGRAY))]]
    nap_tbl = Table(nap_box, colWidths=[68*mm])
    nap_tbl.setStyle(TableStyle([
        ('BOX',          (0, 0), (-1, -1), 0.5, MGRAY),
        ('TOPPADDING',   (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 6),
        ('LEFTPADDING',  (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))

    mp_block = Paragraph('(M.P.)', _ps('mp', size=9, align=TA_CENTER,
                                       color=colors.HexColor('#aaaaaa')))
    sig_block = [[
        Paragraph('____________________', _ps('sl', size=9, align=TA_CENTER)),
    ], [
        Paragraph('Fakturisao', _ps('sl2', size=8, color=DGRAY, align=TA_CENTER)),
    ]]
    sig_tbl = Table(sig_block, colWidths=[52*mm])
    sig_tbl.setStyle(TableStyle([
        ('TOPPADDING',   (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 2),
        ('LEFTPADDING',  (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))

    primio_block = [[
        Paragraph('____________________', _ps('pr', size=9, align=TA_CENTER)),
    ], [
        Paragraph('Primio', _ps('pr2', size=8, color=DGRAY, align=TA_CENTER)),
    ]]
    primio_tbl = Table(primio_block, colWidths=[50*mm])
    primio_tbl.setStyle(TableStyle([
        ('TOPPADDING',   (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 2),
        ('LEFTPADDING',  (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))

    footer_row = [[nap_tbl, mp_block, sig_tbl, primio_tbl]]
    ft = Table(footer_row, colWidths=[68*mm, 22*mm, 52*mm, 28*mm])
    ft.setStyle(TableStyle([
        ('VALIGN',       (0, 0), (-1, -1), 'BOTTOM'),
        ('LEFTPADDING',  (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING',   (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 0),
    ]))
    story.append(ft)

    story.append(Spacer(1, 6*mm))
    story.append(Paragraph(
        f'Generisano: {datetime.now().strftime("%d.%m.%Y.")} | FakturaLako',
        _ps('gen', size=7, color=colors.HexColor('#aaaaaa'), align=TA_CENTER),
    ))

    doc.build(story)
    buf.seek(0)
    return buf


# ── Meni PDF ──────────────────────────────────────────────────────────────────

def generate_meni_pdf(meni: Meni) -> io.BytesIO:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            leftMargin=20*mm, rightMargin=20*mm,
                            topMargin=20*mm, bottomMargin=20*mm)
    story = []

    story.append(Paragraph(
        _safe(meni.naziv_restorana),
        _ps('mt', bold=True, size=26, color=ACCENT, align=TA_CENTER, space_after=4),
    ))
    if meni.podnaslov:
        story.append(Paragraph(
            _safe(meni.podnaslov),
            _ps('ms', size=11, color=colors.HexColor('#555555'), align=TA_CENTER, space_after=6),
        ))
    story.append(HRFlowable(width='100%', thickness=2, color=ACCENT, spaceAfter=8*mm, spaceBefore=4*mm))

    for kat in meni.kategorije:
        story.append(Paragraph(
            _safe(kat.naziv).upper(),
            _ps('kn', bold=True, size=13, color=ACCENT, space_before=4, space_after=2),
        ))
        story.append(HRFlowable(width='100%', thickness=0.5,
                                color=colors.HexColor('#aaaaaa'), spaceAfter=3))

        for stavka in kat.stavke:
            item_rows = [[
                Paragraph(_safe(stavka.naziv), _ps('sn', bold=True, size=10)),
                Paragraph(f'{stavka.cena:,.0f} RSD',
                          _ps('sp', bold=True, size=10, align=TA_RIGHT, color=ACCENT)),
            ]]
            if stavka.opis:
                item_rows.append([
                    Paragraph(_safe(stavka.opis),
                              _ps('sd', size=8, color=colors.HexColor('#666666'))),
                    '',
                ])
            it = Table(item_rows, colWidths=[140*mm, 30*mm])
            it.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('TOPPADDING', (0, 0), (-1, -1), 2),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ]))
            story.append(it)

        story.append(Spacer(1, 5*mm))

    story.append(HRFlowable(width='100%', thickness=0.5, color=MGRAY, spaceAfter=2*mm))
    story.append(Paragraph(
        f'Generisano: {datetime.now().strftime("%d.%m.%Y.")} | FakturaLako',
        _ps('mf', size=7, color=colors.HexColor('#aaaaaa'), align=TA_CENTER),
    ))

    doc.build(story)
    buf.seek(0)
    return buf


# ── Admin decorator ────────────────────────────────────────────────────────────

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('admin_in'):
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated


# ── Routes: public ────────────────────────────────────────────────────────────

@app.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return render_template('index.html')


@app.route('/cenovnik')
def cenovnik():
    return render_template('pricing.html')


# ── Routes: auth ──────────────────────────────────────────────────────────────

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        if User.query.filter_by(email=email).first():
            flash('Korisnik sa ovom email adresom vec postoji.', 'danger')
            return render_template('register.html')
        user = User(
            ime=request.form.get('ime', '').strip(),
            firma=request.form.get('firma', '').strip(),
            pib=request.form.get('pib', '').strip(),
            maticni_broj=request.form.get('maticni_broj', '').strip(),
            adresa=request.form.get('adresa', '').strip(),
            email=email,
            telefon=request.form.get('telefon', '').strip(),
            tekuci_racun=request.form.get('tekuci_racun', '').strip(),
            password_hash=generate_password_hash(request.form.get('password', '')),
            status='pending',
        )
        db.session.add(user)
        db.session.commit()
        flash('Registracija uspesna! Sacekajte aktivaciju naloga od strane administratora.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        user = User.query.filter_by(email=email).first()
        if not user or not check_password_hash(user.password_hash, request.form.get('password', '')):
            flash('Pogresna email adresa ili lozinka.', 'danger')
            return render_template('login.html')
        if user.status == 'pending':
            flash('Vas nalog ceka aktivaciju. Kontaktirajte administratora.', 'warning')
            return render_template('login.html')
        if user.status == 'expired':
            flash('Vas nalog je istekao. Obnovite pretplatu ili kontaktirajte podršku.', 'danger')
            return render_template('login.html')
        login_user(user)
        return redirect(url_for('dashboard'))
    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Uspesno ste se odjavili.', 'info')
    return redirect(url_for('index'))


# ── Routes: dashboard ─────────────────────────────────────────────────────────

@app.route('/dashboard')
@login_required
def dashboard():
    fakture = (Faktura.query
               .filter_by(user_id=current_user.id)
               .order_by(Faktura.created_at.desc()).all())
    return render_template('dashboard.html', fakture=fakture)


# ── Routes: faktura ───────────────────────────────────────────────────────────

@app.route('/faktura/nova', methods=['GET', 'POST'])
@login_required
def nova_faktura():
    if current_user.status != 'active':
        flash('Nalog mora biti aktivan za generisanje faktura.', 'warning')
        return redirect(url_for('cenovnik'))
    if request.method == 'POST':
        nazivi   = request.form.getlist('stavke_naziv[]')
        kolicine = request.form.getlist('stavke_kolicina[]')
        cene     = request.form.getlist('stavke_cena[]')
        jmovi    = request.form.getlist('stavke_jm[]')
        sifre    = request.form.getlist('stavke_sifra[]')

        stavke_data = []
        ukupno_bez_pdv = 0.0
        for naziv, kol, cena, jm, sifra in zip(nazivi, kolicine, cene, jmovi, sifre):
            if naziv.strip():
                k = float(kol or 0)
                c = float(cena or 0)
                u = round(k * c, 2)
                ukupno_bez_pdv += u
                stavke_data.append({'naziv': naziv.strip(), 'kolicina': k, 'cena': c,
                                    'ukupno': u, 'jm': jm.strip() or 'kom',
                                    'sifra': sifra.strip()})

        pdv = round(ukupno_bez_pdv * 0.20, 2)
        ukupno_sa_pdv = round(ukupno_bez_pdv + pdv, 2)

        try:
            datum = datetime.strptime(request.form.get('datum', ''), '%Y-%m-%d').date()
        except ValueError:
            datum = date.today()

        faktura = Faktura(
            user_id=current_user.id,
            broj_fakture=request.form.get('broj_fakture', '').strip(),
            datum=datum,
            rok_placanja=request.form.get('rok_placanja', '').strip(),
            nacin_placanja=request.form.get('nacin_placanja', '').strip(),
            klijent_ime=request.form.get('klijent_ime', '').strip(),
            klijent_adresa=request.form.get('klijent_adresa', '').strip(),
            klijent_pib=request.form.get('klijent_pib', '').strip(),
            klijent_maticni=request.form.get('klijent_maticni', '').strip(),
            napomena=request.form.get('napomena', '').strip(),
            ukupno_bez_pdv=ukupno_bez_pdv,
            pdv=pdv,
            ukupno_sa_pdv=ukupno_sa_pdv,
        )
        db.session.add(faktura)
        db.session.flush()

        for s in stavke_data:
            db.session.add(FakturaStavka(
                faktura_id=faktura.id,
                sifra=s['sifra'],
                naziv=s['naziv'],
                kolicina=s['kolicina'],
                jm=s['jm'],
                cena=s['cena'],
                ukupno=s['ukupno'],
            ))

        db.session.commit()
        flash('Faktura je uspesno kreirana!', 'success')
        return redirect(url_for('faktura_pdf', faktura_id=faktura.id))
    return render_template('faktura.html', today=date.today().isoformat())


@app.route('/faktura/<int:faktura_id>/pdf')
@login_required
def faktura_pdf(faktura_id):
    faktura = Faktura.query.filter_by(id=faktura_id, user_id=current_user.id).first_or_404()
    buf = generate_faktura_pdf(faktura)
    fname = f'faktura_{faktura.broj_fakture}.pdf'.replace('/', '-')
    return send_file(buf, mimetype='application/pdf',
                     as_attachment=True, download_name=fname)


@app.route('/faktura/<int:faktura_id>/obrisi', methods=['POST'])
@login_required
def obrisi_fakturu(faktura_id):
    faktura = Faktura.query.filter_by(id=faktura_id, user_id=current_user.id).first_or_404()
    db.session.delete(faktura)
    db.session.commit()
    flash('Faktura je obrisana.', 'info')
    return redirect(url_for('dashboard'))


# ── Routes: meni ──────────────────────────────────────────────────────────────

@app.route('/meni/novi', methods=['GET', 'POST'])
@login_required
def novi_meni():
    if current_user.status != 'active':
        flash('Nalog mora biti aktivan za generisanje menija.', 'warning')
        return redirect(url_for('cenovnik'))
    if request.method == 'POST':
        meni = Meni(
            user_id=current_user.id,
            naziv_restorana=request.form.get('naziv_restorana', '').strip(),
            podnaslov=request.form.get('podnaslov', '').strip(),
        )
        db.session.add(meni)
        db.session.flush()

        kat_idx = 0
        while True:
            kat_naziv = request.form.get(f'kat_naziv_{kat_idx}')
            if kat_naziv is None:
                break
            if kat_naziv.strip():
                kat = MeniKategorija(meni_id=meni.id, naziv=kat_naziv.strip(), redosled=kat_idx)
                db.session.add(kat)
                db.session.flush()
                st_idx = 0
                while True:
                    st_naziv = request.form.get(f'st_naziv_{kat_idx}_{st_idx}')
                    if st_naziv is None:
                        break
                    if st_naziv.strip():
                        db.session.add(MeniStavka(
                            kategorija_id=kat.id,
                            naziv=st_naziv.strip(),
                            opis=request.form.get(f'st_opis_{kat_idx}_{st_idx}', '').strip(),
                            cena=float(request.form.get(f'st_cena_{kat_idx}_{st_idx}', 0) or 0),
                            redosled=st_idx,
                        ))
                    st_idx += 1
            kat_idx += 1

        db.session.commit()
        flash('Meni je uspesno kreiran!', 'success')
        return redirect(url_for('meni_pdf', meni_id=meni.id))
    return render_template('meni.html')


@app.route('/meni/<int:meni_id>/pdf')
@login_required
def meni_pdf(meni_id):
    meni = Meni.query.filter_by(id=meni_id, user_id=current_user.id).first_or_404()
    buf = generate_meni_pdf(meni)
    fname = f'meni_{meni.naziv_restorana.replace(" ", "_")}.pdf'
    return send_file(buf, mimetype='application/pdf',
                     as_attachment=True, download_name=fname)


@app.route('/meni/<int:meni_id>/obrisi', methods=['POST'])
@login_required
def obrisi_meni(meni_id):
    meni = Meni.query.filter_by(id=meni_id, user_id=current_user.id).first_or_404()
    db.session.delete(meni)
    db.session.commit()
    flash('Meni je obrisan.', 'info')
    return redirect(url_for('dashboard'))


# ── Routes: admin ─────────────────────────────────────────────────────────────

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if session.get('admin_in'):
        return redirect(url_for('admin'))
    if request.method == 'POST':
        if request.form.get('password') == app.config['ADMIN_PASSWORD']:
            session['admin_in'] = True
            return redirect(url_for('admin'))
        flash('Pogresna lozinka.', 'danger')
    return render_template('admin_login.html')


@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_in', None)
    return redirect(url_for('admin_login'))


@app.route('/admin')
@admin_required
def admin():
    users = User.query.order_by(User.created_at.desc()).all()
    counts = {
        'total': User.query.count(),
        'active': User.query.filter_by(status='active').count(),
        'pending': User.query.filter_by(status='pending').count(),
        'expired': User.query.filter_by(status='expired').count(),
    }
    return render_template('admin.html', users=users, counts=counts)


@app.route('/admin/aktiviraj/<int:user_id>', methods=['POST'])
@admin_required
def aktiviraj(user_id):
    user = db.session.get(User, user_id) or abort(404)
    user.status = 'active'
    user.plan = request.form.get('plan', 'basic')
    db.session.commit()
    flash(f'Korisnik {user.email} je aktiviran ({user.plan} plan).', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/deaktiviraj/<int:user_id>', methods=['POST'])
@admin_required
def deaktiviraj(user_id):
    user = db.session.get(User, user_id) or abort(404)
    user.status = 'expired'
    db.session.commit()
    flash(f'Korisnik {user.email} je deaktiviran.', 'info')
    return redirect(url_for('admin'))


@app.route('/admin/pending/<int:user_id>', methods=['POST'])
@admin_required
def set_pending(user_id):
    user = db.session.get(User, user_id) or abort(404)
    user.status = 'pending'
    db.session.commit()
    flash(f'Korisnik {user.email} vraten na pending.', 'info')
    return redirect(url_for('admin'))


# ── Init & run ────────────────────────────────────────────────────────────────

with app.app_context():
    db.create_all()

if __name__ == '__main__':
    app.run(debug=True, port=5001)
