from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
from sqlalchemy.orm import deferred

db = SQLAlchemy()


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(180), nullable=False)
    email = db.Column(db.String(100), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)

    photo = db.relationship('ProfilePhoto', uselist=False, cascade='all, delete-orphan')
    companies = db.relationship('Company', backref='owner')
    resumes = db.relationship('Resume', backref='owner')
    applications = db.relationship('JobApplication', backref='owner')


class Company(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)

    applications = db.relationship('JobApplication', backref='company')

    __table_args__ = (
        db.UniqueConstraint('owner_id', 'name'),
    )


class Resume(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    label = db.Column(db.String(100), nullable=False)

    applications = db.relationship('JobApplication', backref='resume')
    docs=db.relationship('ResumeDocs',backref='resume',uselist=False,cascade='all,delete-orphan')
    __table_args__ = (
        db.UniqueConstraint('owner_id', 'label'),
    )

class ResumeDocs(db.Model):
    resume_id=db.Column(db.Integer,db.ForeignKey('resume.id'),nullable=False,primary_key=True)
    data=db.Column(db.LargeBinary,nullable=False)


class JobApplication(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    resume_id = db.Column(db.Integer, db.ForeignKey('resume.id'), nullable=True)
    title = db.Column(db.String(120), nullable=False)
    job_ref = db.Column(db.String(80), nullable=False)
    deadline = db.Column(db.Date, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    stage = db.Column(db.String(50), default='Saved', nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    applied_on = db.Column(db.DateTime, nullable=True)

    history = db.relationship('History', backref='application',
                              cascade='all, delete-orphan')

    __table_args__ = (
        db.UniqueConstraint('owner_id', 'company_id', 'job_ref'),
    )


class History(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(db.Integer, db.ForeignKey('job_application.id'), nullable=False)
    stage = db.Column(db.String(50), nullable=False)
    changed_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

class ProfilePhoto(db.Model):
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), primary_key=True)
    data = deferred(db.Column(db.LargeBinary, nullable=False))


class Verification(db.Model):
    id = db.Column(db.String(64), primary_key=True)
    purpose = db.Column(db.String(20), nullable=False)
    email = db.Column(db.String(100), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    account_stamp = db.Column(db.String(64))
    code_hash = db.Column(db.String(64), nullable=False)
    new_email = db.Column(db.String(100))
    new_code_hash = db.Column(db.String(64))
    name = db.Column(db.String(180))
    password_hash = db.Column(db.String(255))
    photo = deferred(db.Column(db.LargeBinary))
    expires = db.Column(db.Integer, nullable=False)
    attempts = db.Column(db.Integer, nullable=False, default=5)
