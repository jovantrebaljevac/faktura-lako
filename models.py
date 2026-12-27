from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime

db = SQLAlchemy()


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    ime = db.Column(db.String(100), nullable=False)
    firma = db.Column(db.String(200), nullable=False)
    pib = db.Column(db.String(20), nullable=False)
    maticni_broj = db.Column(db.String(20), default='')
    adresa = db.Column(db.String(300), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    telefon = db.Column(db.String(30), default='')
    tekuci_racun = db.Column(db.String(50), default='')
    password_hash = db.Column(db.String(256), nullable=False)
    status = db.Column(db.String(20), default='pending')  # pending | active | expired
    plan = db.Column(db.String(20), default='none')        # none | basic | pro
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    fakture = db.relationship('Faktura', backref='user', lazy=True,
                              cascade='all, delete-orphan')
    meniji = db.relationship('Meni', backref='user', lazy=True,
                             cascade='all, delete-orphan')


class Faktura(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    broj_fakture = db.Column(db.String(50), nullable=False)
    datum = db.Column(db.Date, nullable=False)
    rok_placanja = db.Column(db.String(50), default='')
    nacin_placanja = db.Column(db.String(100), default='')
    klijent_ime = db.Column(db.String(200), nullable=False)
    klijent_adresa = db.Column(db.String(300), default='')
    klijent_pib = db.Column(db.String(20), default='')
    klijent_maticni = db.Column(db.String(20), default='')
    napomena = db.Column(db.String(500), default='')
    ukupno_bez_pdv = db.Column(db.Float, default=0.0)
    pdv = db.Column(db.Float, default=0.0)
    ukupno_sa_pdv = db.Column(db.Float, default=0.0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    stavke = db.relationship('FakturaStavka', backref='faktura', lazy=True,
                             cascade='all, delete-orphan')


class FakturaStavka(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    faktura_id = db.Column(db.Integer, db.ForeignKey('faktura.id'), nullable=False)
    sifra = db.Column(db.String(50), default='')
    naziv = db.Column(db.String(300), nullable=False)
    kolicina = db.Column(db.Float, nullable=False)
    jm = db.Column(db.String(20), default='kom')
    cena = db.Column(db.Float, nullable=False)
    ukupno = db.Column(db.Float, nullable=False)


class Meni(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    naziv_restorana = db.Column(db.String(200), nullable=False)
    podnaslov = db.Column(db.String(300), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    kategorije = db.relationship(
        'MeniKategorija', backref='meni', lazy=True,
        cascade='all, delete-orphan',
        order_by='MeniKategorija.redosled'
    )


class MeniKategorija(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    meni_id = db.Column(db.Integer, db.ForeignKey('meni.id'), nullable=False)
    naziv = db.Column(db.String(200), nullable=False)
    redosled = db.Column(db.Integer, default=0)

    stavke = db.relationship(
        'MeniStavka', backref='kategorija', lazy=True,
        cascade='all, delete-orphan',
        order_by='MeniStavka.redosled'
    )


class MeniStavka(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    kategorija_id = db.Column(db.Integer, db.ForeignKey('meni_kategorija.id'), nullable=False)
    naziv = db.Column(db.String(300), nullable=False)
    opis = db.Column(db.String(500), default='')
    cena = db.Column(db.Float, nullable=False)
    redosled = db.Column(db.Integer, default=0)
