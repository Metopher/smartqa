import os

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row


load_dotev()
DATABASE_URL=os.environ("DATABASE_URL")


def get_conn():
    conn=psycopg.connect(DATABASE_URL,row_factory=dict_row)
    register_vector(conn)
    return conn

def create_project(name,source=None,spec=None):
    with get_conn() as conn:
        row = conn.execute(
            "INSERT INTO projects (name, source, spec) VALUES (%s, %s, %s) RETURNING id",
            (name, source, spec),
        ).fetchone()
        return row["id"]
