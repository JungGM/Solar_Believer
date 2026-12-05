import joblib
import numpy as np
import pytest
import torch

from scripts.solar_architecture_models import SolarArchitectureNetwork
from scripts.solar_stable_architectures import StableSolarArchitectureNetwork,StableSolarArchitectureExpert


@pytest.mark.parametrize('kind',['resnet','mlp'])
def test_linear_training_output_retains_gradient_after_extremely_negative_logit(kind,tmp_path):
    spec=dict(architecture=kind,width=8,dropout=0.,response='raw')
    sequence=torch.zeros((3,24,26));static=torch.zeros((3,4));plants=torch.zeros(3,dtype=torch.int64)
    models=[SolarArchitectureNetwork(4,1,spec),StableSolarArchitectureNetwork(4,1,spec)]
    gradients=[]
    for model in models:
        torch.nn.init.zeros_(model.head.weight)
        torch.nn.init.constant_(model.head.bias,-100.)
        prediction=model(sequence,static,plants)
        torch.abs(prediction-1.).mean().backward()
        gradients.append(abs(float(model.head.bias.grad)))
    assert gradients[0]<1e-30
    assert gradients[1]>.9
    assert (models[0](sequence,static,plants)>=0).all()
    assert (models[1](sequence,static,plants)<0).all()
    expert=StableSolarArchitectureExpert(spec,bank=None)
    expert.static_count=4;expert.vocabulary={'P':1}
    expert.weights_numpy={k:v.detach().numpy().copy() for k,v in models[1].state_dict().items()}
    path=tmp_path/'expert.joblib';joblib.dump(expert,path)
    restored=joblib.load(path)
    np.testing.assert_array_equal(restored.network()(sequence,static,plants).detach().numpy(),
        models[1](sequence,static,plants).detach().numpy())
