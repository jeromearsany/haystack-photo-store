# app.py  -  runs on COMPUTER A (Windows 11), port 5000
# ROLE: the request-handling application behind the NGINX web proxy.
# It owns no database and no photos. It coordinates the two object stores on Computer B:
#   upload : photo bytes -> photo store (5002), then metadata -> directory (5001)
#   view   : ask directory 'where is it?' -> fetch bytes from photo store -> send to browser

import os
import sys
import uuid

import requests
from flask import Flask, Response, abort, jsonify, redirect, render_template_string, request, url_for

KALI_IP = os.environ.get('KALI_IP')
if not KALI_IP:
    sys.exit('ERROR: KALI_IP is not set. Type:  set KALI_IP=<your Kali IP>  then run again.')

DIRECTORY_URL = 'http://' + KALI_IP + ':5001'
STORAGE_URL = 'http://' + KALI_IP + ':5002'
ALLOWED_TYPES = {'image/jpeg', 'image/png', 'image/gif', 'image/webp'}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = MAX_UPLOAD_BYTES + 1024 * 1024

PAGE = '''<!doctype html>
<html>
<head>
<meta charset='utf-8'>
<title>Haystack Photo Store</title>
<style>
body { font-family: Arial, sans-serif; max-width: 960px; margin: 20px auto; padding: 0 12px; }
.err { background: #fde2e2; border: 1px solid #c00; padding: 8px; }
.grid { display: flex; flex-wrap: wrap; gap: 12px; }
.card { border: 1px solid #ccc; padding: 8px; width: 200px; }
.card img { width: 200px; height: 150px; object-fit: cover; }
small { color: #555; word-break: break-all; }
</style>
</head>
<body>
<h1>Haystack Photo Store</h1>
{% if error %}<p class='err'>{{ error }}</p>{% endif %}
<form action='/upload' method='post' enctype='multipart/form-data'>
  <input type='file' name='photo' accept='image/*' required>
  <button type='submit'>Upload</button>
</form>
<h2>Photos ({{ photos|length }})</h2>
<div class='grid'>
{% for p in photos %}
  <div class='card'>
    <a href='/photo/{{ p.photo_id }}' target='_blank'><img src='/photo/{{ p.photo_id }}' alt='photo'></a>
    <div>{{ p.filename }}</div>
    <small>{{ p.size_bytes }} bytes<br>{{ p.uploaded_at }}<br>{{ p.photo_id }}</small>
    <form action='/delete/{{ p.photo_id }}' method='post'><button type='submit'>Delete</button></form>
  </div>
{% endfor %}
</div>
</body>
</html>'''


@app.route('/')
def index():
    photos, error = [], None
    try:
        reply = requests.get(DIRECTORY_URL + '/list', timeout=5)
        reply.raise_for_status()
        photos = reply.json()
    except requests.RequestException as exc:
        error = 'Directory service unreachable: ' + str(exc)
    return render_template_string(PAGE, photos=photos, error=error)


@app.route('/upload', methods=['POST'])
def upload():
    chosen = request.files.get('photo')
    if chosen is None or chosen.filename == '':
        return 'No file chosen', 400
    if chosen.mimetype not in ALLOWED_TYPES:
        return 'Only JPEG, PNG, GIF or WEBP images are allowed', 400
    data = chosen.read()
    if len(data) == 0 or len(data) > MAX_UPLOAD_BYTES:
        return 'File must be between 1 byte and 10 MB', 400
    photo_id = str(uuid.uuid4())          # random unique id, e.g. 3f2b...-...
    metadata = {
        'photo_id': photo_id,
        'filename': chosen.filename[:100],
        'content_type': chosen.mimetype,
        'size_bytes': len(data),
        'storage_url': STORAGE_URL,       # the directory remembers WHERE the bytes live
    }
    try:
        stored = requests.post(STORAGE_URL + '/store/' + photo_id, data=data, timeout=10)
        if stored.status_code != 201:
            return 'Photo store refused the upload', 502
        registered = requests.post(DIRECTORY_URL + '/directory', json=metadata, timeout=10)
        if registered.status_code != 201:
            requests.delete(STORAGE_URL + '/object/' + photo_id, timeout=10)   # undo: no orphan file
            return 'Directory refused the record', 502
    except requests.RequestException as exc:
        return 'A backend service is unreachable: ' + str(exc), 503
    return redirect(url_for('index'))


@app.route('/photo/<photo_id>')
def photo(photo_id):
    try:
        found = requests.get(DIRECTORY_URL + '/lookup/' + photo_id, timeout=5)   # step 1: ask directory
        if found.status_code == 404:
            abort(404)
        found.raise_for_status()
        meta = found.json()
        blob = requests.get(meta['storage_url'] + '/object/' + photo_id, timeout=10)   # step 2: get bytes
        if blob.status_code == 404:
            abort(404)
        blob.raise_for_status()
    except requests.RequestException as exc:
        return 'Backend problem: ' + str(exc), 503
    return Response(blob.content, mimetype=meta['content_type'], headers={
        'X-Directory-Cache': found.headers.get('X-Directory-Cache', 'unknown'),
        'X-Photo-Cache': blob.headers.get('X-Photo-Cache', 'unknown'),
        'Cache-Control': 'no-cache',      # so the BROWSER does not hide our cache demo
    })


@app.route('/delete/<photo_id>', methods=['POST'])
def delete(photo_id):
    try:
        requests.delete(STORAGE_URL + '/object/' + photo_id, timeout=10)
        requests.delete(DIRECTORY_URL + '/directory/' + photo_id, timeout=10)
    except requests.RequestException as exc:
        return 'A backend service is unreachable: ' + str(exc), 503
    return redirect(url_for('index'))


@app.route('/api/photos')
def api_photos():
    try:
        reply = requests.get(DIRECTORY_URL + '/list', timeout=5)
        reply.raise_for_status()
    except requests.RequestException as exc:
        return jsonify(error=str(exc)), 503
    return jsonify(reply.json())


@app.route('/health')
def health():
    result = {'service': 'front-app', 'directory': 'down', 'storage': 'down'}
    for name, url in (('directory', DIRECTORY_URL), ('storage', STORAGE_URL)):
        try:
            if requests.get(url + '/health', timeout=3).status_code == 200:
                result[name] = 'ok'
        except requests.RequestException:
            pass
    return jsonify(result)


if __name__ == '__main__':
    # 127.0.0.1 = only this laptop. Outsiders must come through NGINX, never straight to the app.
    print('Front app talking to Kali at ' + KALI_IP)
    app.run(host='127.0.0.1', port=5000)
