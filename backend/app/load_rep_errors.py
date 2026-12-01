"""실측 대표오류 그래프값 반영: python -m app.load_rep_errors rep_errors_measured.json"""
import json, sys
from .db import Base, SessionLocal, engine
from .models import RepError

Base.metadata.create_all(engine)
with SessionLocal() as db:
    for item in json.load(open(sys.argv[1], encoding="utf-8")):
        r = db.query(RepError).filter_by(name=item["name"]).first()
        if r:
            r.values, r.source = item["values"], "실측"
            print("갱신:", r.name, f"({item.get('runs', '?')}회 평균)")
    db.commit()
