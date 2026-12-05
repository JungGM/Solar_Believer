"""Verify the additional neural families execute learning on the AMD GPU."""
import numpy as np
import torch
import torch_directml

from scripts.solar_architecture_models import SolarArchitectureNetwork
from scripts.solar_dataset import save_json
from scripts.solar_neural_models import PortableAdamW


def main():
    torch.set_num_threads(2)
    index=next(i for i in range(torch_directml.device_count()) if "RX 5500" in torch_directml.device_name(i))
    device=torch_directml.device(index)
    results=[]
    for architecture in ("gru","tcn","mlp","resnet"):
        torch.manual_seed(20261205)
        spec=dict(architecture=architecture,width=32,dropout=0.)
        model=SolarArchitectureNetwork(20,3,spec).to(device)
        sequence=torch.randn(64,24,26).to(device)
        static=torch.randn(64,20).to(device)
        plants=torch.zeros(64,dtype=torch.int64).to(device)
        target=(.5+.1*static[:,0]).clamp(.1,1.)
        optimizer=PortableAdamW(model.parameters(),lr=.003)
        losses=[]
        for _ in range(20):
            optimizer.zero_grad()
            loss=((model(sequence,static,plants)-target)**2).mean()
            loss.backward()
            optimizer.step()
            losses.append(float(loss.detach().cpu()))
        if not losses[-1]<losses[0]:
            raise ValueError("GPU model did not learn: "+architecture)
        model.eval()
        with torch.no_grad():
            gpu=model(sequence,static,plants).cpu().numpy()
            cpu=SolarArchitectureNetwork(20,3,spec)
            cpu.load_state_dict({k:v.detach().cpu() for k,v in model.state_dict().items()})
            cpu.eval()
            values=cpu(sequence.cpu(),static.cpu(),plants.cpu()).numpy()
        np.testing.assert_allclose(gpu,values,rtol=2e-4,atol=5e-5)
        results.append(dict(architecture=architecture,device=str(next(model.parameters()).device),
            first_loss=losses[0],last_loss=losses[-1],cpu_gpu_max_difference=float(np.max(np.abs(gpu-values)))))
    save_json("docs/reports/jma_gfs_latest_v10/variety_gpu_verification.json",dict(models=results,
        synthetic_device_test_only=True,not_solar_accuracy=True,device_name=torch_directml.device_name(index).rstrip("\x00")))
    print(results,flush=True)


if __name__=="__main__":
    main()
