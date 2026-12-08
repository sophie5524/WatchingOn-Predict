
@app.delete("/api/errors/{err_id}")
def del_error(
    err_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db)
):
    e = db.get(ErrorInterval, err_id)

    if not e:
        raise HTTPException(404, "오류 구간이 없습니다")

    d = own_det(db, user, e.detection_id)

    # 이미 삭제된 오류라면 학습시간을 중복 추가하지 않음
    if not e.deleted:
        # 사용자가 AI 오류를 삭제한 경우
        # 해당 구간의 데이터를 정상 데이터로 인정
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

            # 다른 유효한 오류 구간과 겹치는 데이터는 제외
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

    # 오류 커스텀에 따른 임계치 보정
    services.recalibrate(db, user.id)

    # 변경된 오류 상태로 리포트 갱신
    services.make_report(db, d)

    # 수정된 정상 데이터 기준으로 개인 모델 재학습

    services.train_personal(db, user.id)

    print("[TRAIN CALL] after train_personal", flush=True)

    return {"message": "오류에서 제외되었으며 개인 모델에 반영되었습니다"}
    print("[TRAIN CALL] before train_personal", flush=True)
