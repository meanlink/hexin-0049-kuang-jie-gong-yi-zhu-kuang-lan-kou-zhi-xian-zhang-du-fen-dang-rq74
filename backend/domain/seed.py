from math import exp
from random import Random


def examples():
    rng=Random(202649)
    for i in range(180):
        fraction=round(rng.random(),4)
        tension=rng.randint(7,61)
        lift=round(rng.uniform(0.3,10.8),3)
        fiber="rattan" if i%2 else "bamboo"
        eta=2.7*(tension-25)/15 + 1.45*lift/6 + 0.3*(fraction-0.5) + 0.4*(fiber=="rattan")
        probability=rng.random()
        first=1/(1+exp(eta+0.7))
        second=1/(1+exp(eta-1.40))
        grade=1 if probability<first else 2 if probability<second else 3
        yield f"TENS-{i:03}",fraction,tension,lift,fiber,grade


def seed(conn):
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO basket_rims(code,title,knot_count,fiber) VALUES (%s,%s,%s,%s) ON CONFLICT (code) DO NOTHING",
            [("RIM-BAM-12","竹筐初习口十二节",12,"bamboo"),("RIM-RAT-24","藤线习作篮口二十四节",24,"rattan")],
        )
        cursor.executemany(
            "INSERT INTO tension_examples(code,knot_fraction,tension_cn,lift_mm,fiber,grade) VALUES (%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (code) DO NOTHING", examples(),
        )
