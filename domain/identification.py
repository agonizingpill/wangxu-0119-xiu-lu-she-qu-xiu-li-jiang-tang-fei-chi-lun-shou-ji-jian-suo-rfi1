"""Disambiguate a colloquial specimen name through a two-step handout clue exchange."""
import json

from domain import input as parse, notebooks, specimens
from runtime.errors import BusinessError

FIELDS=("material","provenance","sponsor","label")
FIELD_WORD={"material":"material","provenance":"provenance","sponsor":"collection steward","label":"museum label"}
DECLINE="unknown"
MAX_ANSWERS=2


def norm(value):
    return " ".join(str(value).split()).casefold()


def prompt(field):
    return f"Your old handout should name one {FIELD_WORD[field]}. Which one matches the piece in front of you?"


def separating_field(records,avoid):
    """An unused clue whose values give every candidate its own answer."""
    for field in FIELDS:
        if field in avoid:
            continue
        if len({norm(record[field]) for record in records})==len(records):
            return field
    return None


def choose_field(records,avoid):
    """Pick the cheapest unused clue field that still tells the candidates apart."""
    return separating_field(records,avoid)


def snapshot(records,field):
    return json.dumps(
        [{"serial":record["serial"],"revision":record["revision"],"condition":record["condition"],
          "value":norm(record[field]),"display":str(record[field]).strip()} for record in records],
        ensure_ascii=False,separators=(",",":"),sort_keys=True)


def options(question_row):
    items=json.loads(question_row["option_snapshot"])
    spread={}
    for item in items:
        spread.setdefault(item["value"],item["display"])
    listed=sorted(spread.values(),key=norm)
    return listed+[DECLINE]


def question_public(row,answers):
    return {"question":row["id"],"search":row["search"],"slot":row["slot"],"field":row["field"],
            "prompt":row["prompt"],"options":options(row),
            "attempts_used":answers,"attempts_remaining":max(0,MAX_ANSWERS-answers)}


def usable_candidates(conn,search,contact):
    serials={row["serial"] for row in conn.execute(
        "SELECT DISTINCT n.specimen AS serial FROM search_hits h JOIN notebook_entries n ON n.id=h.entry "
        "WHERE h.search=?",(search,))}
    usable=[specimens.get(conn,serial) for serial in serials]
    return sorted((record for record in usable if specimens.allows(record,contact)),
                  key=lambda record:record["serial"])


def contact_mode(conn,search):
    return bool(parse.one(conn.execute("SELECT * FROM searches WHERE id=?",(search,)),"discovery receipt")["contact"])


def used_fields(conn,search):
    return {row["field"] for row in conn.execute(
        "SELECT q.field FROM identification_answers a JOIN identification_questions q ON q.id=a.question "
        "WHERE q.search=?",(search,))}


def issue(conn,search,slot,records,field):
    identifier=conn.execute(
        "INSERT INTO identification_questions(search,slot,field,prompt,option_snapshot,state) "
        "VALUES(?,?,?,?,?,'open')",
        (search,slot,field,prompt(field),snapshot(records,field))).lastrowid
    return conn.execute("SELECT * FROM identification_questions WHERE id=?",(identifier,)).fetchone()


def lookup_note(extra=None):
    base="Please look up the specimen accession number with the registrar."
    return base if extra is None else f"{base} {extra}"


def session(conn,search):
    return conn.execute("SELECT * FROM identification_sessions WHERE search=?",(search,)).fetchone()


def state_summary(conn,search,outcome="current"):
    opened=session(conn,search)
    if opened is None:
        return None
    question=conn.execute(
        "SELECT * FROM identification_questions WHERE search=? AND state='open' "
        "ORDER BY slot DESC,id DESC LIMIT 1",(search,)).fetchone()
    citation=None
    if opened["state"]=="resolved":
        citation=citation_for(conn,search,opened["resolved_specimen"])
    note=None
    if opened["state"]=="exhausted":
        note=lookup_note()
    elif opened["state"]=="resolved" and citation is None:
        note="The identified specimen or its signed note is no longer usable. "+lookup_note()
    return {"search":search,"state":opened["state"],"outcome":outcome,
            "attempts_used":opened["answers"],
            "attempts_remaining":max(0,MAX_ANSWERS-opened["answers"]),
            "next_question":question_public(question,opened["answers"]) if question is not None else None,
            "citation":citation,"note":note}


def fresh(conn,search):
    """Open the follow-up exchange for an ambiguous receipt, or None when a name is unambiguous."""
    existing=session(conn,search)
    if existing is not None:
        return resume(conn,search,existing)
    return open_exchange(conn,search)


def open_exchange(conn,search):
    contact=contact_mode(conn,search)
    candidates=usable_candidates(conn,search,contact)
    all_serials={row["serial"] for row in conn.execute(
        "SELECT DISTINCT n.specimen AS serial FROM search_hits h JOIN notebook_entries n ON n.id=h.entry "
        "WHERE h.search=?",(search,))}
    if len(all_serials)<2:
        return None
    conn.execute("INSERT INTO identification_sessions(search,state,answers) VALUES(?,'open',0)",(search,))
    if len(candidates)<2:
        return _exhaust(conn,search,
                        "Only one candidate specimen remains usable; the lecturer must confirm it by accession. "
                        +lookup_note())
    field=choose_field(candidates,set())
    if field is None:
        return _exhaust(conn,search,"No handout clue tells the usable specimens apart. "+lookup_note())
    row=issue(conn,search,1,candidates,field)
    summary=state_summary(conn,search,"question")
    summary["next_question"]=question_public(row,0)
    return summary


def resume(conn,search,existing):
    """Return an open exchange, refreshing a stale clue when custody has moved under it."""
    usable=usable_candidates(conn,search,contact_mode(conn,search))
    question=conn.execute(
        "SELECT * FROM identification_questions WHERE search=? AND state='open' "
        "ORDER BY slot DESC,id DESC LIMIT 1",(search,)).fetchone()
    if existing["state"]=="open" and question is not None and stale(conn,question,usable):
        return rebuild(conn,question,scoped(usable,question),existing["answers"],
                       used_fields(conn,search))
    return state_summary(conn,search,"resumed")


def _exhaust(conn,search,note):
    conn.execute("UPDATE identification_sessions SET state='exhausted' WHERE search=?",(search,))
    summary=state_summary(conn,search,"exhausted")
    summary["next_question"]=None
    summary["note"]=note
    return summary


def candidate_set(records,field):
    return [{**{key:record[key] for key in ("serial","revision","condition")},
             "value":norm(record[field]),"display":str(record[field]).strip()} for record in records]


def scoped(usable,row):
    """The usable specimens that belong to this question's own candidate set."""
    allowed={item["serial"] for item in json.loads(row["option_snapshot"])}
    return [record for record in usable if record["serial"] in allowed]


def stale(conn,row,usable):
    stored=json.loads(row["option_snapshot"])
    current=candidate_set(scoped(usable,row),row["field"])
    def signature(item):
        return (item["serial"],item["revision"],item["condition"],item["value"])
    return sorted(map(signature,stored))!=sorted(map(signature,current))


def rebuild(conn,row,usable,answers,used):
    conn.execute("UPDATE identification_questions SET state='invalid' WHERE id=?",(row["id"],))
    if len(usable)<2:
        return _exhaust(conn,row["search"],lookup_note("Too few candidate specimens remain usable."))
    field=choose_field(usable,used)
    if field is None:
        return _exhaust(conn,row["search"],lookup_note("No remaining handout clue tells the candidates apart."))
    refreshed=issue(conn,row["search"],row["slot"],usable,field)
    summary=state_summary(conn,row["search"],"refreshed")
    summary["next_question"]=question_public(refreshed,answers)
    summary["note"]="Candidate custody changed; the clue options were rebuilt without using an answer."
    return summary


def answer(conn,body,_role):
    identifier=parse.whole(body["question"],"clue question",1,10**9)
    row=parse.one(conn.execute("SELECT * FROM identification_questions WHERE id=?",(identifier,)),"clue question")
    opened=session(conn,row["search"])
    if opened is None:
        raise BusinessError("Unknown identification exchange",404)
    usable=usable_candidates(conn,row["search"],contact_mode(conn,row["search"]))
    stored=conn.execute("SELECT * FROM identification_answers WHERE question=?",(identifier,)).fetchone()
    choice=read_choice(body.get("choice"))
    if stored is not None:
        if choice!=stored["choice"]:
            raise BusinessError("This clue question was already answered differently")
        return state_summary(conn,row["search"],"retry")
    if opened["state"]!="open":
        return state_summary(conn,row["search"],"closed")
    if stale(conn,row,usable):
        return rebuild(conn,row,scoped(usable,row),opened["answers"],used_fields(conn,row["search"]))
    listed={item["value"] for item in json.loads(row["option_snapshot"])}
    if choice!=DECLINE and choice not in listed:
        raise BusinessError("Answer must be one of the listed clue options or decline to tell")
    scope=[record for record in scoped(usable,row)]
    narrowed=scope if choice==DECLINE else [record for record in scope if norm(record[row["field"]])==choice]
    attempts=opened["answers"]+1
    resolved=narrowed[0]["serial"] if len(narrowed)==1 else None
    conn.execute("INSERT INTO identification_answers(question,choice,outcome,resolved_specimen) VALUES(?,?,?,?)",
                 (identifier,choice,"answered",resolved))
    conn.execute("UPDATE identification_questions SET state='answered' WHERE id=?",(identifier,))
    if resolved is not None:
        conn.execute("UPDATE identification_sessions SET answers=?,state='resolved',resolved_specimen=? WHERE search=?",
                     (attempts,resolved,row["search"]))
        return state_summary(conn,row["search"],"resolved")
    conn.execute("UPDATE identification_sessions SET answers=? WHERE search=?",(attempts,row["search"]))
    if attempts>=MAX_ANSWERS:
        return _exhaust(conn,row["search"],lookup_note())
    field=choose_field(narrowed,used_fields(conn,row["search"])|{row["field"]})
    if field is None:
        return _exhaust(conn,row["search"],lookup_note("The offered handout clues cannot separate the rest."))
    next_row=issue(conn,row["search"],attempts+1,narrowed,field)
    summary=state_summary(conn,row["search"],"answered")
    summary["next_question"]=question_public(next_row,attempts)
    return summary


def start(conn,body,_role):
    """Return the current clue exchange for a discovery receipt, opening it if needed."""
    search=parse.whole(body["search"],"discovery receipt",1,10**9)
    parse.one(conn.execute("SELECT * FROM searches WHERE id=?",(search,)),"discovery receipt")
    result=fresh(conn,search)
    if result is None:
        return {"search":search,"state":"unambiguous","outcome":"none","attempts_used":0,
                "attempts_remaining":MAX_ANSWERS,"next_question":None,"citation":None,"note":None}
    return result


def read_choice(value):
    if not isinstance(value,str) or not value.strip() or len(value.strip())>140:
        raise BusinessError("Answer must be one of the listed clue options or decline to tell",400)
    chosen=" ".join(value.split())
    return DECLINE if norm(chosen)==DECLINE else norm(chosen)


def citation_for(conn,search,serial):
    if serial is None:
        return None
    contact=contact_mode(conn,search)
    record=specimens.get(conn,serial)
    if not specimens.allows(record,contact):
        return None
    receipt=parse.one(conn.execute("SELECT * FROM searches WHERE id=?",(search,)),"discovery receipt")
    try:
        active=parse.one(conn.execute("SELECT * FROM editions WHERE state='active'"),"search edition")
    except BusinessError:
        return None
    if receipt["edition"]!=active["code"]:
        return None
    hits=conn.execute(
        "SELECT h.entry,n.notebook,n.version,n.theme,n.title,n.excerpt,n.source_line,n.minutes "
        "FROM search_hits h JOIN notebook_entries n ON n.id=h.entry WHERE h.search=? AND n.specimen=? "
        "ORDER BY h.rank",(search,serial)).fetchall()
    for hit in hits:
        if notebooks.indexable(conn,notebooks.row(conn,hit["entry"])):
            return {"serial":serial,"entry":hit["entry"],"notebook":hit["notebook"],"version":hit["version"],
                    "theme":hit["theme"],"title":hit["title"],"excerpt":hit["excerpt"],
                    "line":hit["source_line"],"minutes":hit["minutes"]}
    return None
