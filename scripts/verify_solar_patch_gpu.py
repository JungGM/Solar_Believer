"""Synthetic device/gradient/parity test; not a solar accuracy measurement."""
import numpy as np
import torch
import torch_directml

from scripts.solar_dataset import save_json
from scripts.solar_neural_models import PortableAdamW
from scripts.solar_patch_transformer import PatchSolarNetwork


def main():
    torch.manual_seed(20261205)
    torch.set_num_threads(2)
    index=next(i for i in range(torch_directml.device_count()) if "RX 5500" in torch_directml.device_name(i))
    device=torch_directml.device(index)
    spec=dict(width=64,heads=4,layers=2,patch=4,dropout=0.)
    net=PatchSolarNetwork(40,4,spec).to(device)
    sequence=torch.randn(128,24,26).to(device)
    static=torch.randn(128,40).to(device)
    plants=torch.zeros(128,dtype=torch.int64).to(device)
    target=(.5+.1*static[:,0]).clamp(.1,1.)
    optimizer=PortableAdamW(net.parameters(),lr=.003)
    losses=[]
    for _ in range(30):
        optimizer.zero_grad()
        loss=((net(sequence,static,plants)-target)**2).mean()
        loss.backward()
        optimizer.step()
        losses.append(float(loss.detach().cpu()))
    net.eval()
    with torch.no_grad():
        gpu=net(sequence,static,plants).cpu().numpy()
        cpu=PatchSolarNetwork(40,4,spec)
        cpu.load_state_dict({k:v.detach().cpu() for k,v in net.state_dict().items()})
        cpu.eval()
        expected=cpu(sequence.cpu(),static.cpu(),plants.cpu()).numpy()
    np.testing.assert_allclose(gpu,expected,rtol=2e-4,atol=5e-5)
    if not losses[-1]<losses[0]:
        raise ValueError("GPU optimizer did not learn")
    result=dict(device_name=torch_directml.device_name(index).rstrip("\x00"),tensor_device=str(next(net.parameters()).device),
        first_loss=losses[0],last_loss=losses[-1],steps=len(losses),
        cpu_gpu_max_absolute_difference=float(np.max(np.abs(gpu-expected))),
        synthetic_device_check_only=True,not_solar_forecast_accuracy=True)
    save_json("docs/reports/jma_gfs_latest_v10/patch_gpu_verification.json",result)
    print(result,flush=True)


if __name__=="__main__":
    main()
