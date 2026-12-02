from hashlib import sha256
import json

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from domain.features import vector


def distribution(linear, cuts):
    first = expit(cuts[0] - linear)
    second = expit(cuts[1] - linear)
    return np.column_stack((first,second-first,1-second))


def fit(history):
    matrix = np.asarray([vector(r["knot_fraction"],r["tension_cn"],r["lift_mm"],r["fiber"]) for r in history])
    labels = np.asarray([r["grade"]-1 for r in history])

    def objective(params):
        beta=params[:4]
        cuts=params[4], params[4]+np.exp(params[5])
        probabilities=distribution(matrix @ beta,cuts)
        return -np.log(np.clip(probabilities[np.arange(len(labels)),labels],1e-10,1)).sum() + 0.5*np.dot(beta,beta)

    result=minimize(objective,np.array([0,0,0,0,-0.8,0.5]),method="L-BFGS-B",
                    bounds=[(-8,8)]*5+[(-3,3)])
    if not result.success:
        raise ValueError("Cumulative link likelihood optimization failed")
    first, spread=result.x[-2:]
    return result.x[:4].tolist(), [float(first),float(first+np.exp(spread))], float(result.fun), sha256(
        json.dumps(history,sort_keys=True).encode(),
    ).hexdigest()


def infer(vector, weights, cuts):
    values=distribution(np.asarray([np.dot(vector,weights)]),cuts)[0]
    return int(np.argmax(values))+1,[round(float(p),6) for p in values]
