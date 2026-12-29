"""Email codes and profile image handling for ApplyPilot."""
import hmac
import os
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from io import BytesIO

from email_validator import validate_email, EmailNotValidError
from flask import current_app, flash, redirect, session, url_for
from PIL import Image, ImageOps
from sqlalchemy import or_

from models import db, Verification, ProfilePhoto

PURPOSES = {
    'login': 'Log in',
    'register': 'Create your account',
    'email': 'Change your email',
    'password': 'Change your password',
}


def valid_email(value):
    try:
        address = validate_email(value.strip().lower(), check_deliverability=False,
                                 allow_smtputf8=False).ascii_email
        return address if len(address) <= 100 else None
    except EmailNotValidError:
        return None


def read_photo(upload):
    if not upload or not upload.filename:
        return None
    limit = 2 * 1024 * 1024
    data = upload.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Choose a photo of 2 MB or less.')
    try:
        with Image.open(BytesIO(data), formats=['JPEG', 'PNG']) as image:
            if image.width * image.height > 16000000:
                raise ValueError('Choose a photo under 16 megapixels.')
            image.thumbnail((512, 512), Image.Resampling.LANCZOS)
            image = ImageOps.exif_transpose(image).convert('RGB')
            image.info.clear()
            output = BytesIO()
            image.save(output, 'JPEG', quality=88)
            return output.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError('Choose a valid JPG or PNG image.') from error


def save_profile(user, name, photo):
    user.name = name
    if photo:
        db.session.merge(ProfilePhoto(user_id=user.id, data=photo))


def digest(text):
    return hmac.digest(current_app.secret_key.encode(), text.encode(), 'sha256').hex()


def account_stamp(user):
    return digest(f'{user.id}:{user.email}:{user.password}')


def send_code(address, purpose, code):
    sender = os.environ.get('SMTP_USER')
    password = os.environ.get('SMTP_PASSWORD')
    if not sender or not password:
        raise OSError('SMTP credentials missing')
    message = EmailMessage()
    message['From'] = sender
    message['To'] = address
    message['Subject'] = f'ApplyPilot | {purpose}'
    message.set_content(f'{purpose} on ApplyPilot. Your verification code is {code}.\n'
                        'It expires in 10 minutes. Never share this code.\n'
                        'If you did not request this, ignore this message.')
    with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=12, context=ssl.create_default_context()) as server:
        server.login(sender, password.replace(' ', ''))
        server.send_message(message)


def begin_verification(purpose, email, user=None, **changes):
    back = 'profile' if purpose in ('email', 'password') else purpose
    now = int(time.time())
    addresses = [email]
    if changes.get('new_email'):
        addresses.append(changes['new_email'])
    Verification.query.filter(Verification.expires <= now).delete()
    recent = Verification.query.filter(
        or_(Verification.email.in_(addresses), Verification.new_email.in_(addresses)),
        Verification.expires > now + 540
    ).first()
    if recent:
        flash('Please wait a minute before requesting another code.')
        return redirect(url_for('verify' if recent.id == session.get('pending') else back))

    token = secrets.token_hex(32)
    code = f'{secrets.randbelow(1000000):06d}'
    pending = Verification(id=token, purpose=purpose, email=email, expires=now + 600,
                           code_hash=digest(token + code), **changes)
    if user:
        pending.user_id = user.id
        pending.account_stamp = account_stamp(user)
    if pending.new_email:
        second = f'{secrets.randbelow(1000000):06d}'
        pending.new_code_hash = digest(token + 'new' + second)
    db.session.add(pending)
    db.session.commit()
    try:
        send_code(email, PURPOSES[purpose], code)
        if pending.new_email:
            send_code(pending.new_email, 'Confirm your new email', second)
    except (OSError, ValueError, smtplib.SMTPException):
        db.session.delete(pending)
        db.session.commit()
        flash('Could not send the verification email. Check the mail settings and try again.')
        return redirect(url_for(back))

    session['pending'] = token
    return redirect(url_for('verify'))


def codes_match(pending, form):
    supplied = digest(pending.id + form.get('code', '').strip())
    correct = hmac.compare_digest(supplied, pending.code_hash)
    if pending.new_email:
        second = digest(pending.id + 'new' + form.get('new_code', '').strip())
        correct &= hmac.compare_digest(second, pending.new_code_hash)
    return correct
