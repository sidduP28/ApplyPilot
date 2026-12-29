from datetime import date, datetime
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy import func
from flask import abort,Flask,render_template,request,url_for,session,flash,redirect,send_file
from werkzeug.security import generate_password_hash,check_password_hash
from models import User,History,JobApplication,Resume,Company,ResumeDocs,db
from io import BytesIO
from pypdf import PdfReader

import os
import secrets
import time
from flask_wtf.csrf import CSRFProtect
from models import Verification, ProfilePhoto
from verification import (PURPOSES, account_stamp, begin_verification, codes_match,
                          read_photo, save_profile, valid_email)

app=Flask(__name__)

app.config['SECRET_KEY'] = os.getenv('SECRET_KEY') or secrets.token_hex(32)
app.config['MAX_CONTENT_LENGTH'] = 6 * 1024 * 1024
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
CSRFProtect(app)
app.config['SQLALCHEMY_DATABASE_URI']='sqlite:///job.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)

STAGES = ['Saved', 'Applied', 'Interview', 'Offer', 'Rejected', 'Withdrawn']
MAX_PDF_SIZE = 5 * 1024 * 1024
NEXT_STAGES = {
    'Saved': ['Applied', 'Interview', 'Offer', 'Rejected', 'Withdrawn'],
    'Applied': ['Interview', 'Offer', 'Rejected', 'Withdrawn'],
    'Interview': ['Offer', 'Rejected', 'Withdrawn'],
    'Offer': [],
    'Rejected': [],
    'Withdrawn': []
}
app.jinja_env.globals['next_stages'] = NEXT_STAGES


@app.context_processor
def profile_header():
    user_id = session.get('user_id')
    header_user = db.session.get(User, user_id) if user_id else None
    return {'header_user': header_user}


@app.route('/')
def home():
    if 'user_id' not in session:
        return render_template('home.html')

    user = db.session.get(User, session['user_id'])
    if user is None:
        session.clear()
        return redirect(url_for('login'))

    q = request.args.get('q', '').strip()
    company = request.args.get('company_id', type=int)
    stage = request.args.get('stage', '').strip()
    view=request.args.get('view','table')
    query = JobApplication.query.filter_by(owner_id=user.id)
    if q:
        query = query.filter(
            JobApplication.title.ilike(f'%{q}%')
        )
    if company:
        query = query.filter_by(company_id=company)
    if stage:
        query = query.filter_by(stage=stage)

    applications = query.order_by(
        JobApplication.created_at.desc(), JobApplication.id.desc()
    ).all()
    if view=='kanban':
        board={}
        for stage in STAGES:
            board[stage]=[]
        for application in applications:
            board[application.stage].append(application)
        return render_template('home.html', user=user,applications=applications,board=board,view=view,stages=STAGES)
    return render_template('home.html', user=user, applications=applications)


@app.before_request
def check_session():
    if 'user_id' in session and request.endpoint != 'static':
        user = db.session.get(User, session['user_id'])
        if not user or session.get('stamp') != account_stamp(user):
            session.clear()


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, request.form.get('pass', '')):
            session.clear()
            return begin_verification('login', user.email, user)
        flash('Invalid login credentials.')
    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = valid_email(request.form.get('email', ''))
        password = request.form.get('pass', '')
        if not name or len(name) > 180 or not email:
            flash('Enter a valid name and email address.')
        elif len(password.strip()) < 12:
            flash('Use a password with at least 12 characters.')
        elif password != request.form.get('confirm_password'):
            flash('Passwords do not match.')
        elif User.query.filter_by(email=email).first():
            flash('This email is already registered.')
        else:
            session.clear()
            return begin_verification('register', email, name=name,
                                      password_hash=generate_password_hash(password))
    return render_template('register.html')


@app.route('/verify', methods=['GET', 'POST'])
def verify():
    token = session.get('pending')
    pending = db.session.get(Verification, token) if token else None
    back = 'profile' if 'user_id' in session else 'login'
    now = int(time.time())
    if not pending or pending.expires <= now or pending.attempts <= 0:
        session.pop('pending', None)
        flash('This code is expired or unavailable. Please start again.')
        return redirect(url_for(back))

    purpose = pending.purpose
    user = db.session.get(User, pending.user_id) if pending.user_id else None
    if purpose in ('email', 'password') and pending.user_id != session.get('user_id'):
        abort(403)
    if pending.user_id and (not user or pending.account_stamp != account_stamp(user)):
        session.pop('pending', None)
        flash('Your account changed. Please start again.')
        return redirect(url_for(back))

    if request.method == 'GET':
        return render_template('verify.html', pending=pending, title=PURPOSES[purpose],
                               back='register' if purpose == 'register' else back)

    # Claim the code in the same transaction as the update, so it works only once.
    active = Verification.query.filter(Verification.id == token, Verification.attempts > 0,
                                       Verification.expires > now)
    if not codes_match(pending, request.form):
        active.update({Verification.attempts: Verification.attempts - 1})
        db.session.commit()
        flash('Incorrect verification code. Check your email and try again.')
        return redirect(url_for('verify'))

    photo = pending.photo
    if active.delete(synchronize_session=False) != 1:
        db.session.rollback()
        flash('This code is no longer valid.')
        return redirect(url_for(back))

    if purpose == 'register':
        user = User(name=pending.name, email=pending.email, password=pending.password_hash)
        db.session.add(user)
    elif purpose == 'email':
        user.email = pending.new_email
        with db.session.no_autoflush:
            save_profile(user, pending.name, photo)
    elif purpose == 'password':
        user.password = pending.password_hash

    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        session.pop('pending', None)
        flash('This email is already registered.')
        return redirect(url_for(back))

    session.clear()
    session['user_id'] = user.id
    session['stamp'] = account_stamp(user)
    if purpose in ('login', 'register'):
        flash('Email verified. You are logged in.')
        return redirect(url_for('home'))
    flash('Email updated.' if purpose == 'email' else 'Password updated.')
    return redirect(url_for('profile'))


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    flash("Logged out successfully")
    return redirect(url_for('login'))


@app.route('/companies/new',methods=["POST","GET"])
def add_company():
    if 'user_id' not in session:
        flash("need to login to acess this route")
        return redirect(url_for('login'))
    if request.method=='POST':
        new_company=request.form['name'].strip().title()
        if not new_company:
            flash("Company name cannot be empty")
            return render_template('company_new.html')
        company=Company.query.filter_by(
            name=new_company,
            owner_id=session['user_id']).first()
        if company is not None:
            flash("Company name already exists")
            return render_template('company_new.html')
        else:
            new=Company(
                name=new_company,
                owner_id=session['user_id']
            )
            db.session.add(new)
            db.session.commit()
            flash("Company added successfully")
            return redirect(url_for('home'))
    return render_template('company_new.html')




@app.route('/applications/new',methods=['POST','GET'])
def new_application():
    if 'user_id' not in session:
        flash('Please log in to save an application.')
        return redirect(url_for('login'))

    owner_id = session['user_id']
    companies = Company.query.filter_by(owner_id=owner_id).all()
    resumes = Resume.query.filter_by(owner_id=owner_id).all()

    if request.method == 'POST':
        company_id = request.form.get('company_id', type=int)
        resume_id = request.form.get('resume_id', type=int)
        title = request.form.get('title', '').strip()
        job_ref = request.form.get('job_ref', '').strip()
        notes = request.form.get('notes', '').strip()
        deadline_text = request.form.get('deadline', '').strip()

        if not company_id or not title or not job_ref:
            flash('Choose a company and enter a job title and reference.')
            return redirect(url_for('new_application'))

        if len(title) > 120 or len(job_ref) > 80:
            flash('Use up to 120 characters for the title and 80 for the reference.')
            return redirect(url_for('new_application'))

        if company_id not in [company.id for company in companies]:
            abort(404)
        if request.form.get('resume_id') and resume_id not in [resume.id for resume in resumes]:
            abort(404)

        try:
            deadline = date.fromisoformat(deadline_text) if deadline_text else None
        except ValueError:
            flash('Enter a valid deadline.')
            return redirect(url_for('new_application'))

        existing = JobApplication.query.filter_by(
            owner_id=owner_id, company_id=company_id, job_ref=job_ref
        ).first()
        if existing:
            flash('You already saved this job reference for this company.')
            return redirect(url_for('new_application'))

        stage = request.form.get('stage', 'Saved')
        if stage not in STAGES:
            abort(400)
        if stage in ('Applied', 'Interview', 'Offer') and deadline and deadline < date.today():
            flash('The deadline has passed. You can still save this as a draft.')
            return render_template('application_new.html', companies=companies, resumes=resumes, stages=STAGES)

        new = JobApplication(
            company_id=company_id, owner_id=owner_id, resume_id=resume_id,
            title=title, job_ref=job_ref, deadline=deadline, notes=notes, stage='Saved'
        )
        try:
            db.session.add(new)
            db.session.flush()
            record_stage(new, 'Saved')
            if stage != 'Saved':
                advance_stage(new, stage)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash('Could not save the application. Please try again.')
            return redirect(url_for('new_application'))

        flash('Application saved successfully.')
        return redirect(url_for('home'))

    return render_template('application_new.html', companies=companies, resumes=resumes, stages=STAGES)


def advance_stage(application, stage):
    # Fill in skipped steps before recording the selected stage.
    if application.stage == 'Saved' and stage in ('Interview', 'Offer'):
        record_stage(application, 'Applied')
    if application.stage == 'Applied' and stage == 'Offer':
        record_stage(application, 'Interview')
    record_stage(application, stage)


def record_stage(application, stage):
    now = datetime.now()
    application.stage = stage
    if stage == 'Applied' and application.applied_on is None:
        application.applied_on = now
    db.session.add(History(application_id=application.id, stage=stage, changed_at=now))


@app.route('/applications/<int:id>')
def application_details(id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    application = JobApplication.query.filter_by(
        id=id, owner_id=session['user_id']
    ).first_or_404()
    history = History.query.filter_by(application_id=id).order_by(
        History.changed_at.asc(), History.id.asc()
    ).all()
    expired = application.deadline and application.deadline < date.today()
    return render_template('application_details.html', application=application,
                           history=history, expired=expired, stages=STAGES)


@app.route('/applications/<int:id>/stage', methods=['POST'])
def update_stage(id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    application = JobApplication.query.filter_by(
        id=id, owner_id=session['user_id']
    ).first_or_404()
    stage = request.form.get('stage')
    if stage not in STAGES:
        flash('That status change is unavailable.')
    elif stage == application.stage:
        flash('Status unchanged.')
    elif stage not in NEXT_STAGES[application.stage]:
        flash('You cannot move backward or change a final status.')
    elif (application.stage == 'Saved' and stage in ('Applied', 'Interview', 'Offer')
          and application.deadline and application.deadline < date.today()):
        flash('The deadline has passed.')
    else:
        try:
            advance_stage(application, stage)
            db.session.commit()
            flash('Application status updated.')
        except SQLAlchemyError:
            db.session.rollback()
            flash('Could not update the status. Please try again.')
    return redirect(url_for('application_details', id=id))

@app.route('/resumes/new',methods=['GET','POST'])
def new_resumes():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if request.method=='POST':
        label=request.form.get('label','').strip()
        pdf=request.files.get('pdf')

        if not label:
            flash("Resume name cannot be empty")
            return redirect(url_for('new_resumes'))
        existing=Resume.query.filter_by(label=label,owner_id=session['user_id']).first()
        if existing is not None:
            flash('Resume already exists')
            return redirect(url_for('new_resumes'))
        new=Resume(
            owner_id=session['user_id'], 
            label=label
        )
        if pdf and pdf.filename:
            if not pdf.filename.lower().endswith('.pdf'):
                flash('Only pdfs are allowed')
                return redirect(url_for('new_resumes'))

            data=pdf.read(MAX_PDF_SIZE+1)
            if not data:
                flash('The uploaded file is empty')
                return redirect(url_for('new_resumes'))

            if len(data) > MAX_PDF_SIZE:
                flash('PDF size cannot exceed 5 MB')
                return redirect(url_for('new_resumes'))

            if not data.startswith(b'%PDF-'):
                flash('Invalid PDF file')
                return redirect(url_for('new_resumes'))
            try:
                reader = PdfReader(BytesIO(data))

                if reader.is_encrypted:
                    flash('Password-protected PDFs are not supported')
                    return redirect(url_for('new_resumes'))

                if len(reader.pages) == 0:
                    flash('The PDF has no pages')
                    return redirect(url_for('new_resumes'))

            except Exception:
                flash('Invalid or corrupted PDF')
                return redirect(url_for('new_resumes'))

            new.docs = ResumeDocs(data=data)

        db.session.add(new)
        db.session.commit()
        return redirect(url_for('new_resumes'))
    resumes = Resume.query.filter_by(owner_id=session['user_id']).all()
    return render_template('resume_new.html',resumes=resumes)


@app.route('/resumes/<int:resume_id>/download')
def download_pdf(resume_id):
    if 'user_id' not in session:
        flash('Login then come here')
        return redirect(url_for('login'))
    resume=Resume.query.filter_by(id=resume_id,owner_id=session['user_id']).first_or_404()
    if resume.docs is None:
        abort(404)
    return send_file(
        BytesIO(resume.docs.data),
        mimetype='application/pdf',
        as_attachment=True,
        download_name=f'{resume.label}.pdf'
        )

@app.route('/resumes/<int:resume_id>/delete', methods=['POST'])
def delete_resume(resume_id):
    if 'user_id' not in session:
        flash('Login before deleting')
        return redirect(url_for('login'))
    resume = Resume.query.filter_by(
        id=resume_id, owner_id=session['user_id']
    ).first_or_404()

    count = Resume.query.join(JobApplication).filter(Resume.id == resume.id).count()
    if count:
        noun = 'application' if count == 1 else 'applications'
        flash(f'This résumé is assigned to {count} {noun}. '
              'Reassign or unlink it before deleting it.')
        return redirect(url_for('new_resumes'))

    try:
        db.session.delete(resume)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash('Could not delete the résumé. Please try again.')
    else:
        flash('Résumé deleted successfully.')

    return redirect(url_for('new_resumes'))

@app.route('/applications/<int:id>/edit',methods=['GET','POST'])
def edit_applications(id):
    if 'user_id' not in session:
        flash('Please login before editing this')
        return redirect(url_for('login'))
    owner_id = session['user_id']
    application = JobApplication.query.filter_by(id=id, owner_id=owner_id).first_or_404()
    resumes = Resume.query.filter_by(owner_id=owner_id).all()

    if request.method == 'POST':
        draft = application.stage == 'Saved' and all(
            entry.stage == 'Saved' for entry in application.history
        )
        if draft:
            title = request.form.get('title', '').strip()
            job_ref = request.form.get('job_ref', '').strip()
            resume_id = request.form.get('resume_id', type=int)
            deadline = request.form.get('deadline', '')

            if not title or not job_ref:
                flash('Title and job reference are required.')
                return redirect(url_for('edit_applications', id=id))

            if request.form.get('resume_id') and resume_id not in [r.id for r in resumes]:
                abort(404)

            existing = JobApplication.query.filter_by(
                owner_id=owner_id, company_id=application.company_id, job_ref=job_ref
            ).filter(JobApplication.id != id).first()
            if existing:
                flash('This job reference already exists for this company.')
                return redirect(url_for('edit_applications', id=id))

            try:
                application.deadline = date.fromisoformat(deadline) if deadline else None
            except ValueError:
                flash('Enter a valid deadline.')
                return redirect(url_for('edit_applications', id=id))

            application.title = title
            application.job_ref = job_ref
            application.resume_id = resume_id

        application.notes = request.form.get('notes', '').strip()
        db.session.commit()
        flash('Application updated successfully.' if draft else 'Only notes were updated.')
        return redirect(url_for('application_details', id=id))

    return render_template('application_edit.html', application=application, resumes=resumes)


@app.route('/applications/<int:id>/delete',methods=["POST"])
def delete_application(id):
    if 'user_id' not in session:
        flash('Login before using this route')
        return redirect(url_for('login'))
    application=JobApplication.query.filter_by(id=id,owner_id=session['user_id']).first()
    if application is None:
        flash('Can not find the application')
        return redirect(url_for('home'))
    db.session.delete(application)
    db.session.commit()
    return redirect(url_for('home'))

@app.route('/analytics')
def analytics():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    applications=JobApplication.query.filter_by(owner_id=session['user_id'])
    total=applications.count()
    saved=applications.filter_by(stage='Saved').count()
    applied=applications.filter_by(stage='Applied').count()
    interview=applications.filter_by(stage='Interview').count()
    offer=applications.filter_by(stage='Offer').count()
    rejected=applications.filter_by(stage='Rejected').count()
    withdraw=applications.filter_by(stage='Withdrawn').count()
    
    history_query = applications.join(History).with_entities(JobApplication.id)
    submitted = history_query.filter(History.stage != 'Saved').distinct().count()
    invitations = history_query.filter(History.stage.in_(['Interview', 'Offer'])).distinct().count()
    if submitted > 0:
        interview_rate = round((invitations/submitted)*100, 2)
        offer_rate = round((offer/submitted)*100, 2)
    else:
        interview_rate = 0
        offer_rate = 0

    resumes = Resume.query.filter_by(owner_id=session['user_id']).all()
    resume_stats = []
    for resume in resumes:
        resume_history = history_query.filter(JobApplication.resume_id == resume.id)
        resume_submitted = resume_history.filter(History.stage != 'Saved').distinct().count()
        resume_invitations = resume_history.filter(History.stage.in_(['Interview', 'Offer'])).distinct().count()

        if resume_submitted > 0:
            resume_rate = round(resume_invitations / resume_submitted * 100, 2)
        else:
            resume_rate = 0

        resume_stats.append({
            'label': resume.label,
            'submitted': resume_submitted,
            'invitations': resume_invitations,
            'rate': resume_rate
        })

    companies = applications.join(Company).with_entities(Company.name,
                func.count(JobApplication.id)
                ).group_by(Company.name).all()

    by_company = dict(companies)

    month = func.strftime('%Y-%m', JobApplication.created_at)
    months = applications.with_entities(
        month, func.count(JobApplication.id)
    ).group_by(month).order_by(month.desc()).all()
    by_month = dict(months)

    return render_template(
        'analytics.html',
        total=total,
        saved=saved,
        submitted=submitted,
        applied=applied,
        interview=interview,
        invitations=invitations,
        offers=offer,
        rejected=rejected,
        withdrawn=withdraw,
        interview_rate=interview_rate,
        offer_rate=offer_rate,
        resume_stats=resume_stats,
        by_company=by_company,
        by_month=by_month
    )

@app.route('/profile')
def profile():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    user = db.session.get(User, session['user_id'])
    photo_url = url_for('profile_photo') if user.photo else None
    return render_template('profile.html', user=user, photo_url=photo_url)


@app.get('/profile/photo')
def profile_photo():
    if 'user_id' not in session:
        abort(401)
    photo = db.get_or_404(ProfilePhoto, session['user_id'])
    response = send_file(BytesIO(photo.data), mimetype='image/jpeg')
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@app.post('/profile/edit')
def edit_profile():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    user = db.session.get(User, session['user_id'])
    name = request.form.get('name', '').strip()
    email = valid_email(request.form.get('email', ''))
    if not name or len(name) > 180 or not email:
        flash('Enter a valid name and email address.')
        return redirect(url_for('profile'))
    if User.query.filter(User.email == email, User.id != user.id).first():
        flash('This email is already registered.')
        return redirect(url_for('profile'))
    try:
        photo = read_photo(request.files.get('photo'))
    except ValueError as error:
        flash(str(error))
        return redirect(url_for('profile'))

    if email != user.email:
        if not check_password_hash(user.password, request.form.get('email_password', '')):
            flash('Enter your current password to change your email.')
            return redirect(url_for('profile'))
        return begin_verification('email', user.email, user, new_email=email, name=name, photo=photo)

    save_profile(user, name, photo)
    db.session.commit()
    flash('Profile saved.')
    return redirect(url_for('profile'))


@app.post('/profile/change-password')
def change_password():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    user = db.session.get(User, session['user_id'])
    current = request.form.get('current_password', '')
    password = request.form.get('new_password', '')
    if not check_password_hash(user.password, current):
        flash('Current password is incorrect.')
    elif len(password.strip()) < 12 or password == current:
        flash('Choose a different password with at least 12 characters.')
    elif password != request.form.get('confirm_password'):
        flash('Passwords do not match.')
    else:
        return begin_verification('password', user.email, user,
                                  password_hash=generate_password_hash(password))
    return redirect(url_for('profile'))


if __name__ == '__main__':
    with app.app_context():
        db.create_all()

    if not os.getenv('SMTP_USER') or not os.getenv('SMTP_PASSWORD'):
        from getpass import getpass
        import sys
        if sys.stdin.isatty():
            os.environ['SMTP_USER'] = input('Gmail sender address: ').strip()
            os.environ['SMTP_PASSWORD'] = getpass('Gmail app password (hidden): ')
        else:
            print('Set SMTP_USER and SMTP_PASSWORD to enable verification email.')
    app.run()
