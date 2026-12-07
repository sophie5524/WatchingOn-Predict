
def train_personal(db: Session, user_id: int, new_detection: Detection | None = None):
    pm = db.query(PersonalModel).filter_by(user_id=user_id).first()
    if not pm:
        pm = PersonalModel(user_id=user_id)

    dets = (
        db.query(Detection)
        .filter(
            Detection.user_id == user_id,
            Detection.status.in_(["저장됨", "자동저장됨"])
        )
        .all()
    )

    mats = []
    total_normal_samples = 0

    for d in dets:
        active_errors = (
            db.query(ErrorInterval)
            .filter_by(detection_id=d.id, deleted=False)
            .all()
        )

        cleared_ai_errors = (
            db.query(ErrorInterval)
            .filter_by(
                detection_id=d.id,
                source="AI탐지",
                deleted=True
            )
            .all()
        )

        rows = (
            db.query(Measurement)
            .filter_by(detection_id=d.id)
            .order_by(Measurement.ts)
            .all()
        )

        normal = []

        for r in rows:
            in_active_error = any(
                e.start <= r.ts <= e.end
                for e in active_errors
            )

            if in_active_error:
                continue

            in_cleared_error = any(
                e.start <= r.ts <= e.end
                for e in cleared_ai_errors
            )

            if (
                r.risk is None
                or r.risk < config.RISK_ALERT
                or in_cleared_error
            ):
                normal.append(r)

        total_normal_samples += len(normal)

        if len(normal) >= config.WINDOW:
            mats.append(
                ai.windows_from_matrix(ai.to_matrix(normal))
            )

    # 모든 정상 학습 가능 데이터 기준으로 시간 재계산
    pm.train_hours = round(
        total_normal_samples * config.INTERVAL_SEC / 3600,
        2
    )

    X = np.vstack(mats) if mats else np.empty((0, 18))

    if (
        pm.train_hours >= config.PERSONAL_MIN_HOURS
        and len(X) >= 200
    ):
        pm.version = (pm.version or 0) + 1

        b = ai.train_bundle(X)

        pm.model_path = ai.save_bundle(
            b, user_id, pm.version
        )

        pm.normal_dist = [
            round(v, 4) for v in b.dist[::50]
        ]

        pm.trained_at = datetime.utcnow()
        pm.active = True

    db.add(pm)
    db.commit()
