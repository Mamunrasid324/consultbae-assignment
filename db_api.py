from http.server import HTTPServer, BaseHTTPRequestHandler
import json
import sqlite3

DB_PATH = r"C:\Users\mamun rasid\Downloads\consultbae-assignment-completed\consultbae_work\db\merged.db"

class DBHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body = json.loads(self.rfile.read(content_length)) if content_length > 0 else {}
        
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        c = conn.cursor()
        
        if self.path == '/query':
            email = body.get('email') or ''
            phone = body.get('phone') or ''
            c.execute('''
                SELECT person_id, canonical_name, canonical_email, canonical_phone, sources 
                FROM people 
                WHERE (canonical_email IS NOT NULL AND canonical_email <> '' AND canonical_email = ?) 
                   OR (canonical_phone IS NOT NULL AND canonical_phone <> '' AND canonical_phone = ?) 
                LIMIT 1
            ''', (email, phone))
            row = c.fetchone()
            result = dict(row) if row else {}
            
        elif self.path == '/insert':
            c.execute('''
                INSERT INTO people (canonical_name, canonical_email, canonical_phone, canonical_city, sources) 
                VALUES (?, ?, ?, ?, ?)
            ''', (body.get('name'), body.get('email'), body.get('phone'), body.get('city'), body.get('source')))
            conn.commit()
            result = {'status': 'inserted', 'person_id': c.lastrowid}
        else:
            result = {'error': 'endpoint not found'}

        conn.close()
        
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(result).encode('utf-8'))

if __name__ == '__main__':
    print("DB API Server running on http://localhost:5000")
    HTTPServer(('127.0.0.1', 5000), DBHandler).serve_forever()
