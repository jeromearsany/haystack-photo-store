# storage_service.py  -  runs on COMPUTER B (Kali VM), port 5002
# ROLE: the PHOTO object store. It stores and returns the raw picture bytes.
#   Permanent storage : files in ~/haystack/photos  (one file per photo id)
#   In-memory cache   : Redis (container haystack-redis-photo, port 6380)

import os
import re

import redis
from flask import Flask, Response, jsonify, request

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 12 * 1024 * 1024   # refuse requests bigger than 12 MB

PHOTO_DIR = os.path.expanduser('~/haystack/photos')
os.makedirs(PHOTO_DIR, exist_ok=True)                  # create the folder if missing
CACHE_TTL_SECONDS = 600                                # forget cached photos after 10 minutes
MAX_CACHEABLE_BYTES = 2 * 1024 * 1024                  # do not cache photos bigger than 2 MB
ID_PATTERN = re.compile(r'^[A-Za-z0-9-]{1,64}$')       # blocks path tricks like ../../etc

cache = redis.Redis(host='127.0.0.1', port=6380, socket_timeout=2)   # raw bytes, no decoding


def photo_path(photo_id):
    return os.path.join(PHOTO_DIR, photo_id + '.bin')


def cache_key(photo_id):
    return 'photo:' + photo_id


def cache_forget(photo_id):
    try:
        cache.delete(cache_key(photo_id))
    except redis.RedisError:
        pass


@app.route('/store/<photo_id>', methods=['POST'])
def store(photo_id):
    if not ID_PATTERN.match(photo_id):
        return jsonify(error='invalid photo id'), 400
    data = request.get_data()
    if not data:
        return jsonify(error='empty body'), 400
    path = photo_path(photo_id)
    temp_path = path + '.tmp'
    with open(temp_path, 'wb') as handle:   # write to a temp file first...
        handle.write(data)
    os.replace(temp_path, path)             # ...then rename in one atomic step (no half-written photos)
    cache_forget(photo_id)
    return jsonify(status='stored', bytes=len(data)), 201


@app.route('/object/<photo_id>', methods=['GET'])
def get_object(photo_id):
    if not ID_PATTERN.match(photo_id):
        return jsonify(error='invalid photo id'), 400
    key = cache_key(photo_id)
    try:
        cached = cache.get(key)
    except redis.RedisError:
        cached = None
    if cached is not None:                  # CACHE HIT: served from RAM, no disk read
        return Response(cached, mimetype='application/octet-stream',
                        headers={'X-Photo-Cache': 'HIT'})
    path = photo_path(photo_id)
    if not os.path.exists(path):
        return jsonify(error='photo not found'), 404
    with open(path, 'rb') as handle:        # CACHE MISS: read from disk
        data = handle.read()
    state = 'MISS'
    if len(data) <= MAX_CACHEABLE_BYTES:
        try:
            cache.setex(key, CACHE_TTL_SECONDS, data)
        except redis.RedisError:
            state = 'BYPASS'                # cache is down; still serve from disk
    else:
        state = 'SKIP-TOO-BIG'
    return Response(data, mimetype='application/octet-stream',
                    headers={'X-Photo-Cache': state})


@app.route('/object/<photo_id>', methods=['DELETE'])
def delete_object(photo_id):
    if not ID_PATTERN.match(photo_id):
        return jsonify(error='invalid photo id'), 400
    cache_forget(photo_id)
    path = photo_path(photo_id)
    if os.path.exists(path):
        os.remove(path)
    return jsonify(status='deleted'), 200


@app.route('/health')
def health():
    redis_state = 'down'
    try:
        cache.ping()
        redis_state = 'ok'
    except redis.RedisError:
        pass
    files = [name for name in os.listdir(PHOTO_DIR) if name.endswith('.bin')]
    return jsonify(service='storage', redis=redis_state, files_stored=len(files))


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5002)
