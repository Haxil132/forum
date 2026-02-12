import os
import threading
import asyncio
import boto3
from botocore.exceptions import NoCredentialsError, ClientError
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.utils import secure_filename
from config import Config
from models import db, User, Post, Like, Comment, Message, ProfileLike, ProfileComment, LoginRequest
from datetime import datetime
import random
import string
from bot import send_login_request
import uuid

app = Flask(__name__)
app.config.from_object(Config)
db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'register'

# ---------- S3 клиент (универсальный) ----------
session = boto3.session.Session()
s3_client = session.client(
    service_name='s3',
    endpoint_url=Config.S3_ENDPOINT,
    aws_access_key_id=Config.S3_ACCESS_KEY,
    aws_secret_access_key=Config.S3_SECRET_KEY,
    region_name=Config.S3_REGION
)

def upload_to_s3(file, folder='uploads'):
    """Загружает файл в S3-совместимое хранилище и возвращает публичный URL."""
    if not file:
        return None
    try:
        # Уникальное имя файла
        ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else 'bin'
        filename = f"{folder}/{uuid.uuid4()}.{ext}"
        
        # Загружаем с публичным доступом
        s3_client.upload_fileobj(
            file,
            Config.S3_BUCKET,
            filename,
            ExtraArgs={'ACL': 'public-read'}
        )
        # Формируем публичный URL (если задан S3_PUBLIC_URL, используем его, иначе создаём из endpoint)
        if Config.S3_PUBLIC_URL:
            url = f"{Config.S3_PUBLIC_URL}/{filename}"
        else:
            url = f"{Config.S3_ENDPOINT}/{Config.S3_BUCKET}/{filename}"
        return url
    except NoCredentialsError:
        print("Ошибка: не найдены учетные данные S3")
        return None
    except ClientError as e:
        print(f"Ошибка клиента S3: {e}")
        return None
    except Exception as e:
        print(f"Ошибка загрузки в S3: {e}")
        return None

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ---------- Регистрация через Telegram ----------
@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form['username'].strip()
        if not username:
            flash('Имя пользователя не может быть пустым.')
            return redirect(url_for('register'))
        if User.query.filter_by(username=username).first():
            flash('Это имя уже занято.')
            return redirect(url_for('register'))

        reg_code = User.generate_code(25)
        while User.query.filter_by(registration_code=reg_code).first():
            reg_code = User.generate_code(25)

        user = User(
            username=username,
            registration_code=reg_code,
            reg_status='pending',
            avatar='/static/default_avatar.png'  # явно задаём заглушку
        )
        db.session.add(user)
        db.session.commit()
        return redirect(url_for('verify', username=username))
    return render_template('register.html')

@app.route('/verify/<username>', methods=['GET', 'POST'])
def verify(username):
    user = User.query.filter_by(username=username).first_or_404()
    if user.reg_status == 'verified':
        flash('Аккаунт уже подтверждён.')
        return redirect(url_for('login'))
    if request.method == 'POST':
        code = request.form['code'].strip()
        if code == user.verification_code:
            user.reg_status = 'verified'
            db.session.commit()
            login_user(user)
            flash('Регистрация завершена! Добро пожаловать.')
            return redirect(url_for('index'))
        else:
            flash('Неверный код подтверждения.')
    return render_template('verify.html', user=user)

# ---------- Вход через Telegram ----------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form['username'].strip()
        user = User.query.filter_by(username=username, reg_status='verified').first()
        if not user or not user.telegram_id:
            flash('Пользователь не найден или не завершил регистрацию.')
            return redirect(url_for('login'))

        code = User.generate_code(15)
        while LoginRequest.query.filter_by(code=code).first():
            code = User.generate_code(15)
        login_req = LoginRequest(user_id=user.id, code=code)
        db.session.add(login_req)
        db.session.commit()

        try:
            threading.Thread(target=lambda: asyncio.run(send_login_request(user, code))).start()
        except Exception as e:
            print('Ошибка отправки боту:', e)

        return render_template('login_wait.html', code=code, username=username)
    return render_template('login.html')

@app.route('/check_login/<code>')
def check_login(code):
    login_req = LoginRequest.query.filter_by(code=code).first()
    if login_req and login_req.status == 'confirmed':
        user = User.query.get(login_req.user_id)
        login_user(user)
        return jsonify({'status': 'confirmed'})
    return jsonify({'status': 'pending'})

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

# ---------- Главная лента форума ----------
@app.route('/')
def index():
    page = request.args.get('page', 1, type=int)
    posts = Post.query.order_by(Post.created_at.desc()).paginate(page=page, per_page=5, error_out=False)
    return render_template('index.html', posts=posts)

# ---------- Создание поста ----------
@app.route('/post/create', methods=['POST'])
@login_required
def create_post():
    title = request.form['title']
    description = request.form['description']
    text = request.form['text']
    file = request.files.get('file')
    file_url = upload_to_s3(file)

    post = Post(title=title, description=description, text=text, file_url=file_url, user_id=current_user.id)
    db.session.add(post)
    db.session.commit()
    flash('Пост опубликован!')
    return redirect(url_for('index'))

# ---------- Лайки постов ----------
@app.route('/post/<int:post_id>/like', methods=['POST'])
@login_required
def like_post(post_id):
    post = Post.query.get_or_404(post_id)
    like = Like.query.filter_by(user_id=current_user.id, post_id=post_id).first()
    if like:
        db.session.delete(like)
        db.session.commit()
        return jsonify({'liked': False, 'count': post.likes.count()})
    else:
        like = Like(user_id=current_user.id, post_id=post_id)
        db.session.add(like)
        db.session.commit()
        return jsonify({'liked': True, 'count': post.likes.count()})

# ---------- Комментарии ----------
@app.route('/post/<int:post_id>/comment', methods=['POST'])
@login_required
def add_comment(post_id):
    text = request.form['text']
    comment = Comment(text=text, user_id=current_user.id, post_id=post_id)
    db.session.add(comment)
    db.session.commit()
    return redirect(request.referrer or url_for('index'))

# ---------- Репост ----------
@app.route('/post/<int:post_id>/repost', methods=['POST'])
@login_required
def repost(post_id):
    original = Post.query.get_or_404(post_id)
    new_post = Post(
        title=f"Репост: {original.title}",
        description=original.description,
        text=original.text,
        file_url=original.file_url,
        user_id=current_user.id,
        is_repost=True,
        original_post_id=original.id
    )
    db.session.add(new_post)
    db.session.commit()
    flash('Пост переслан на вашу страницу!')
    return redirect(url_for('index'))

# ---------- Профиль ----------
@app.route('/profile/<username>')
def profile(username):
    user = User.query.filter_by(username=username).first_or_404()
    posts = Post.query.filter_by(user_id=user.id).order_by(Post.created_at.desc()).all()
    profile_like = None
    if current_user.is_authenticated:
        profile_like = ProfileLike.query.filter_by(user_id=current_user.id, profile_user_id=user.id).first()
    profile_comments = ProfileComment.query.filter_by(profile_user_id=user.id).order_by(ProfileComment.created_at.desc()).all()
    return render_template('profile.html', profile_user=user, posts=posts, profile_like=profile_like, profile_comments=profile_comments)

@app.route('/profile/edit', methods=['GET', 'POST'])
@login_required
def edit_profile():
    if request.method == 'POST':
        current_user.bio = request.form['bio']
        current_user.profile_post = request.form['profile_post']
        file = request.files.get('avatar')
        if file:
            avatar_url = upload_to_s3(file, folder='avatars')
            if avatar_url:
                current_user.avatar = avatar_url
        db.session.commit()
        flash('Профиль обновлён')
        return redirect(url_for('profile', username=current_user.username))
    return render_template('edit_profile.html')

@app.route('/profile/<int:profile_user_id>/like', methods=['POST'])
@login_required
def like_profile(profile_user_id):
    is_like = request.form.get('is_like') == 'true'
    like = ProfileLike.query.filter_by(user_id=current_user.id, profile_user_id=profile_user_id).first()
    if like:
        like.is_like = is_like
    else:
        like = ProfileLike(user_id=current_user.id, profile_user_id=profile_user_id, is_like=is_like)
        db.session.add(like)
    db.session.commit()
    return jsonify({'success': True})

@app.route('/profile/<int:profile_user_id>/comment', methods=['POST'])
@login_required
def profile_comment(profile_user_id):
    text = request.form['text']
    comment = ProfileComment(user_id=current_user.id, profile_user_id=profile_user_id, text=text)
    db.session.add(comment)
    db.session.commit()
    flash('Комментарий добавлен')
    return redirect(url_for('profile', username=User.query.get(profile_user_id).username))

# ---------- Личные сообщения ----------
@app.route('/messages')
@login_required
def messages_list():
    sent_ids = db.session.query(Message.receiver_id).filter(Message.sender_id == current_user.id).distinct()
    received_ids = db.session.query(Message.sender_id).filter(Message.receiver_id == current_user.id).distinct()
    user_ids = set([r[0] for r in sent_ids.union(received_ids).all()])
    chat_users = User.query.filter(User.id.in_(user_ids)).all()
    return render_template('messages.html', chat_users=chat_users)

@app.route('/messages/<username>')
@login_required
def chat(username):
    other = User.query.filter_by(username=username).first_or_404()
    messages = Message.query.filter(
        ((Message.sender_id == current_user.id) & (Message.receiver_id == other.id)) |
        ((Message.sender_id == other.id) & (Message.receiver_id == current_user.id))
    ).order_by(Message.timestamp).all()
    return render_template('chat.html', other=other, messages=messages)

@app.route('/send_message', methods=['POST'])
@login_required
def send_message():
    receiver_id = request.form['receiver_id']
    text = request.form.get('text', '')
    file = request.files.get('file')
    file_url = upload_to_s3(file, folder='messages')
    msg = Message(sender_id=current_user.id, receiver_id=receiver_id, text=text, file_url=file_url)
    db.session.add(msg)
    db.session.commit()
    return jsonify({'status': 'ok', 'timestamp': msg.timestamp.isoformat()})

@app.route('/get_messages/<int:receiver_id>')
@login_required
def get_messages(receiver_id):
    after = request.args.get('after')
    query = Message.query.filter(
        ((Message.sender_id == current_user.id) & (Message.receiver_id == receiver_id)) |
        ((Message.sender_id == receiver_id) & (Message.receiver_id == current_user.id))
    )
    if after:
        query = query.filter(Message.timestamp > datetime.fromisoformat(after))
    messages = query.order_by(Message.timestamp).all()
    return jsonify([{
        'id': m.id,
        'sender_id': m.sender_id,
        'text': m.text,
        'file_url': m.file_url,
        'timestamp': m.timestamp.isoformat(),
        'is_me': m.sender_id == current_user.id
    } for m in messages])

# ---------- Middleware проверки авторизации ----------
@app.before_request
def check_auth():
    public_routes = ['register', 'verify', 'login', 'check_login', 'static']
    if not current_user.is_authenticated:
        if request.endpoint not in public_routes and not request.endpoint.startswith('static'):
            flash('Пожалуйста, зарегистрируйтесь или войдите.')
            return redirect(url_for('register'))

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)
