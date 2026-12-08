
@app.delete("/api/errors/{err_id}")
def del_error(
    err_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db)
):
    print("[DELETE ERROR] API entered", flush=True)

    e = db.get(ErrorInterval, err_id)

    if not e:
        raise HTTPException(404, "오류 구간이 없습니다")

    d = own_det(db, user, e.detection_id)

    if not e.deleted:
        if e.source == "AI탐지":
            rows = (
                db.query(Measurement)
                .filter(
                    Measurement.detection_id == d.id,
                    Measurement.ts >= e.start,
                    Measurement.ts <= e.end
                )
                .all()
            )

            other_errors = (
                db.query(ErrorInterval)
                .filter(
                    ErrorInterval.detection_id == d.id,
                    ErrorInterval.deleted.is_(False),
                    ErrorInterval.id != e.id
                )
                .all()
            )

            eligible_rows = [
                r for r in rows
                if not any(
                    other.start <= r.ts <= other.end
                    for other in other_errors
                )
            ]

            restored_hours = (
                len(eligible_rows) * config.INTERVAL_SEC / 3600
            )

            pm = (
                db.query(PersonalModel)
                .filter_by(user_id=user.id)
                .first()
            )

            if not pm:
                pm = PersonalModel(user_id=user.id)

            pm.train_hours = round(
                (pm.train_hours or 0) + restored_hours, 2
            )

            db.add(pm)

        e.deleted = True
        db.commit()

    print("[TRAIN CALL] before recalibrate", flush=True)
    services.recalibrate(db, user.id)

    services.make_report(db, d)

    print("[TRAIN CALL] before train_personal", flush=True)

    services.train_personal(db, user.id)

    print("[TRAIN CALL] after train_personal", flush=True)

    return {
        "message": "오류에서 제외되었으며 개인 모델에 반영되었습니다"
    }
