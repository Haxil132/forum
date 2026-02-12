import os

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'hard-to-guess-string')
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL', 'sqlite:///site.db')
    if SQLALCHEMY_DATABASE_URI and SQLALCHEMY_DATABASE_URI.startswith('postgres://'):
        SQLALCHEMY_DATABASE_URI = SQLALCHEMY_DATABASE_URI.replace('postgres://', 'postgresql://', 1)
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Telegram Bot
    BOT_TOKEN = os.environ.get('BOT_TOKEN')
    
    # S3-совместимое хранилище (Backblaze, Cloudflare R2, Selectel, VK, Yandex и т.д.)
    S3_ACCESS_KEY = os.environ.get('S3_ACCESS_KEY')
    S3_SECRET_KEY = os.environ.get('S3_SECRET_KEY')
    S3_BUCKET = os.environ.get('S3_BUCKET')
    S3_ENDPOINT = os.environ.get('S3_ENDPOINT')          # например: https://s3.us-west-002.backblazeb2.com
    S3_PUBLIC_URL = os.environ.get('S3_PUBLIC_URL')      # например: https://your-bucket.s3.us-west-002.backblazeb2.com
    S3_REGION = os.environ.get('S3_REGION', 'us-west-002')  # для некоторых S3
    
    # URL сайта
    SITE_URL = os.environ.get('SITE_URL', 'https://yourapp.onrender.com')
