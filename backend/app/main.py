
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
        e.deleted = True
        db.commit()

    print("[TRAIN CALL] before recalibrate", flush=True)

    services.recalibrate(db, user.id)

    services.make_report(db, d)

    print("[TRAIN CALL] before train_personal", flush=True)

    pm = services.train_personal(db, user.id)

    print(
        f"[TRAIN CALL] after train_personal "
        f"hours={pm.train_hours}, "
        f"active={pm.active}, "
        f"version={pm.version}",
        flush=True
    )

    return {
        "message": "오류에서 제외되었으며 개인 모델 학습을 확인했습니다",
        "train_hours": pm.train_hours,
        "personal": pm.active,
        "version": pm.version
    }
