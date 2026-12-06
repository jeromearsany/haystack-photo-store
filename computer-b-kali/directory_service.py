# directory_service.py  -  runs on COMPUTER B (Kali VM), port 5001
# ROLE: the DIRECTORY object store. It answers: 'what is photo X and where does it live?'
# It stores METADATA only (name, size, type, location) - never the picture itself.
#   Permanent storage : MongoDB (container haystack-mongo, port 27017)
#   In-memory cache   : Redis   (container haystack-redis-dir, port 6379)

import json
import re
import time

import redis
from flask import Flask, jsonify, request
from pymongo import ASCENDING, MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

app = Flask(__name__)

MONGO_URI = 'mongodb://127.0.0.1:27017'   # 127.0.0.1 = this same machine only
REDIS_HOST = '127.0.0.1'
REDIS_PORT = 6379
CACHE_TTL_SECONDS = 300                   # a cached entry is forgotten after 5 minutes
ID_PATTERN = re.compile(r'^[A-Za-z0-9-]{1,64}$')   # ids: letters, digits, dashes only

mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
directory = mongo_client['haystack']['directory']   # database 'haystack', collection 'directory'
directory.create_index([('photo_id', ASCENDING)], unique=True)   # fast lookups, no duplicate ids

cache = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True, socket_timeout=2)


def cache_key(photo_id):
    return 'dir:' + photo_id


def cache_forget(photo_id):
    try:
        cache.delete(cache_key(photo_id))
    except redis.RedisError:
        pass   # cache down is not fatal: MongoDB is the source of truth


@app.route('/directory', methods=['POST'])
def register_photo():
    data = request.get_json(silent=True) or {}
    required = ['photo_id', 'filename', 'content_type', 'size_bytes', 'storage_url']
    missing = [name for name in required if name not in data]
    if missing:
        return jsonify(error='missing fields: ' + ', '.join(missing)), 400
    if not isinstance(data['photo_id'], str) or not ID_PATTERN.match(data['photo_id']):
        return jsonify(error='invalid photo_id'), 400
    record = {name: data[name] for name in required}
    record['uploaded_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
    try:
        directory.insert_one(record)
    except DuplicateKeyError:
        return jsonify(error='photo_id already exists'), 409
    except PyMongoError as exc:
        return jsonify(error='database error: ' + str(exc)), 503
    cache_forget(record['photo_id'])
    return jsonify(status='registered', photo_id=record['photo_id']), 201


@app.route('/lookup/<photo_id>')
def lookup(photo_id):
    key = cache_key(photo_id)
    try:
        cached = cache.get(key)
    except redis.RedisError:
        cached = None
    if cached:                                   # CACHE HIT: answered from RAM
        response = jsonify(json.loads(cached))
        response.headers['X-Directory-Cache'] = 'HIT'
        return response
    try:                                         # CACHE MISS: ask MongoDB
        record = directory.find_one({'photo_id': photo_id}, {'_id': 0})
    except PyMongoError as exc:
        return jsonify(error='database error: ' + str(exc)), 503
    if record is None:
        return jsonify(error='photo not found'), 404
    state = 'MISS'
    try:
        cache.setex(key, CACHE_TTL_SECONDS, json.dumps(record))   # remember it for next time
    except redis.RedisError:
        state = 'BYPASS'                         # cache is down; still answer correctly
    response = jsonify(record)
    response.headers['X-Directory-Cache'] = state
    return response


@app.route('/list')
def list_photos():
    try:
        records = list(directory.find({}, {'_id': 0}).sort('uploaded_at', -1).limit(100))
    except PyMongoError as exc:
        return jsonify(error='database error: ' + str(exc)), 503
    return jsonify(records)


@app.route('/directory/<photo_id>', methods=['DELETE'])
def delete_photo(photo_id):
    try:
        result = directory.delete_one({'photo_id': photo_id})
    except PyMongoError as exc:
        return jsonify(error='database error: ' + str(exc)), 503
    cache_forget(photo_id)                       # never keep a cached copy of a deleted record
    if result.deleted_count == 0:
        return jsonify(error='photo not found'), 404
    return jsonify(status='deleted'), 200


@app.route('/health')
def health():
    status = {'service': 'directory', 'mongo': 'down', 'redis': 'down'}
    try:
        mongo_client.admin.command('ping')
        status['mongo'] = 'ok'
    except PyMongoError:
        pass
    try:
        cache.ping()
        status['redis'] = 'ok'
    except redis.RedisError:
        pass
    return jsonify(status), (200 if status['mongo'] == 'ok' else 503)


if __name__ == '__main__':
    # host 0.0.0.0 = listen on every network card so the Windows laptop can reach us
    app.run(host='0.0.0.0', port=5001)
