from domain import features, inspection_store, link_model, rims


def grade(conn, item_id):
    item=inspection_store.row(conn,item_id,lock=True)
    if item["state"]!="queued":
        return {"state":item["state"],"processed":False}
    historical=rims.examples(conn)
    if len(historical)<40 or len({r["grade"] for r in historical})<3:
        return hold(conn,item_id,"missing_ordinal_calibration")
    try:
        weights,cuts,loss,digest=link_model.fit(historical)
    except ValueError as error:
        return hold(conn,item_id,str(error))
    rim=rims.rim(conn,item["rim_code"])
    outcomes=[]
    for sample in inspection_store.reads(conn,item_id):
        grade_value,prob=link_model.infer(features.at_knot(rim,sample),weights,cuts)
        outcomes.append({"knot":sample["knot"],"grade":grade_value,"probabilities":prob})
        conn.execute("UPDATE knot_reads SET grade=%s,grade_probabilities=%s WHERE inspection_id=%s AND knot=%s",
                     (grade_value,prob,item_id,sample["knot"]))
    target=max(outcomes,key=lambda row:(row["grade"],row["probabilities"][-1],-row["knot"]))["knot"]
    conn.execute(
        "INSERT INTO inspected_models(inspection_id,weights,cut_low,cut_high,loss,calibration_digest) VALUES (%s,%s,%s,%s,%s,%s)",
        (item_id,weights,*cuts,loss,digest),
    )
    conn.execute("UPDATE rim_inspections SET state='graded',target_knot=%s WHERE id=%s",(target,item_id))
    return {"state":"graded","method":"Proportional-odds cumulative link","data_rows":len(historical),
            "cutoffs":cuts,"digest":digest,"target_knot":target,"grades":outcomes}


def hold(conn,item,reason):
    conn.execute("UPDATE rim_inspections SET state='unsupported',hold_reason=%s WHERE id=%s",(reason,item))
    return {"state":"unsupported","reason":reason}
