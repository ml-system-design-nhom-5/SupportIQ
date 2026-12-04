import json,csv,re,sys,random,pathlib,hashlib
import numpy as np, torch
R=pathlib.Path('/home/guts/PerProj/SupportIQ'); sys.path[:0]=[str(R/'eval/context_masking'),str(R/'ai-service')]
from transformers import AutoTokenizer,AutoModelForSequenceClassification
M=R/'artifacts/models/candidates/fit3-v19'
tok=AutoTokenizer.from_pretrained(M,local_files_only=True)
model=AutoModelForSequenceClassification.from_pretrained(M,local_files_only=True).eval().requires_grad_(False)
LAB=[model.config.id2label[i] for i in range(len(model.config.id2label))]; LI={l:i for i,l in enumerate(LAB)}
NUM=re.compile(r"\[(NAME|EMAIL|PHONE|CARD|ADDRESS|ORDER_ID|TRACKING_ID|TRANSACTION_ID|LITERAL)_[1-9][0-9]{0,2}\]")
norm=lambda t:NUM.sub(r'[\1]',t)
enc=lambda t:tok.encode(norm(t),add_special_tokens=False)
CORE=set("track_order cancel_order delivery_time delivery_issue shipping_costs return_policy return_product refund_policy request_refund refund_status payment_issue human_agent".split())
_c={}
def probs(idl):
    """softmax for lists of content ids; each cut to 62, dynamic padding (masked), cached."""
    keys=[tuple(x[:62]) for x in idl]; todo=sorted({k for k in keys if k not in _c},key=len)
    for i in range(0,len(todo),64):
        b=todo[i:i+64]; n=max(map(len,b))+2
        ids=torch.full((len(b),n),tok.pad_token_id); am=torch.zeros((len(b),n),dtype=torch.long)
        for j,k in enumerate(b):
            s=[tok.cls_token_id,*k,tok.sep_token_id]; ids[j,:len(s)]=torch.tensor(s); am[j,:len(s)]=1
        with torch.no_grad(): p=torch.softmax(model(input_ids=ids,attention_mask=am).logits,-1).numpy()
        for k,q in zip(b,p): _c[k]=q
    return np.stack([_c[k] for k in keys])
def psv(f): return [l.split('|',1) for l in open(R/f).read().splitlines()[1:] if l]
def J(f): return [json.loads(l) for l in open(f) if l.strip()]
CTX=[("I bake cakes for the local market on Saturdays and the kitchen is usually full of flour before anyone else in the house is awake.","The scales I got from you two years ago are still going, and the refund for the cracked jug was dealt with long ago."),
("We have a new puppy who chews the furniture and sleeps on the stairs, and the children have named him after a cartoon character.","The bed I ordered for him last month turned up fine, and I have nothing bad to say about that delivery at all."),
("My office moved across town in May and the commute is now an hour each way, with two trains and a rather slow bus.","Back then I cancelled a desk with you, it was sorted out the same day, and everyone was very kind about it."),
("I am studying for my final exams and drinking far too much coffee, while my flatmates practise the drums in the next room.","I once had a payment fail on your site but that cleared up by itself, and the books came in perfect condition."),
("It has rained every day since we came back from holiday and the garden looks like a small lake with a fence around it.","The raincoat I returned in spring is ancient history, I got the money and bought a better one the week after that."),
("My brother is learning the guitar and plays the same three chords all evening, which is sweet but also slowly driving us mad.","He asked your team about opening hours once, got an answer immediately, and he has been a fan of the shop ever since."),
("Our football club is celebrating fifty years and I have been put in charge of decorations, invitations, music and also the sandwiches.","Earlier this year a package of flags went missing and you found it, so that is all behind us now, thankfully."),
("I have lived in this house for thirty years and every cupboard is full of things that my late husband intended to repair some day.","The exchange I made in January went well, the jacket fits, and my daughter says that the colour makes me look younger."),
("The new baby arrived three weeks ago, healthy and loud, so please excuse any typing errors as I am holding him in one arm.","The pram we bought from you came with free shipping, which was nice, and it already has mud on all of its wheels."),
("I cycle to work along the river and in autumn the path is covered with leaves, so that you never know what is below them.","A helmet I tracked with you last year arrived on time, and I have recommended the shop to the rest of my team.")]
def dev():
    rows=[dict(id=f'dv{i}',intent=y,text=t,slice='short_v1') for i,(y,t) in enumerate(psv('data/intent/dev/v1/cases.synthetic-dev-only.psv'))]
    rows+=[dict(id=f'de{i}',intent=y,text=t,slice='short_esc') for i,(y,t) in enumerate(psv('data/intent/dev_escalation/v1/cases.synthetic-dev-only.psv'))]
    ind=[r for r in J(R/'data/intent/dev_independent/v1/cases.synthetic-dev-only.jsonl') if r['kind']=='labelled']
    rows+=[dict(id='di'+r['id'],intent=r['true_intent'],text=r['text'],slice='short_ind') for r in ind]
    g=random.Random(7)
    for r in ind:
        a,b=CTX[g.randrange(len(CTX))]; t=r['text'].strip(); t=t if t[-1] in '.?!' else t+'.'
        for p,x in (('head',f'{t} {a} {b}'),('mid',f'{a} {t} {b}'),('tail',f'{a} {b} {t}')):
            rows.append(dict(id=f"dl{r['id']}-{p}",intent=r['true_intent'],text=x,slice='long_'+p))
    return rows
def acm():
    from supportiq_masking_eval.dataset import read_frozen_dataset
    d=read_frozen_dataset(R/'experiments/adaptive_context_masking/frozen_dataset')
    return [dict(id=e.example_id,intent=e.intent,text=e.text,slice=e.category,ex=e) for e in d.examples]
def unseen():
    raw=(R/'experiments/longtail/unseen/cases.jsonl').read_bytes()
    assert hashlib.sha256(raw).hexdigest()==(R/'experiments/longtail/unseen/sha256').read_text()
    return [json.loads(l) for l in raw.decode().splitlines()]
def train():
    part={r['sample_id']:r['partition'] for r in csv.DictReader(open(R/'data/datasets/splits/06-11-2026-00/split_assignments.csv'))}
    t=[(r['intent'],r['instruction']) for r in csv.DictReader(open(R/'data/datasets/processed/06-11-2026-00/cleaned.csv')) if part[r['sample_id']]=='train']
    return t, [tuple(x) for x in psv('data/intent/train_supplement/v3/rows.synthetic-dev-only.psv')]
from supportiq_masking_eval import methods as ME
from supportiq_masking_eval.statistics import macro_f1,mcnemar_exact,per_class
