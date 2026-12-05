"""Separate linear-training-output neural experts; legacy networks stay intact."""
import torch

from scripts.solar_architecture_models import SolarArchitectureNetwork,SolarArchitectureExpert


class StableSolarArchitectureNetwork(SolarArchitectureNetwork):
    def __init__(self,static_count,plants,spec):
        if spec["architecture"] not in {"mlp","resnet"}:
            raise ValueError("Linear-output stabilization is defined for MLP/ResNet")
        super().__init__(static_count,plants,spec)

    def forward(self,sequence,static,plants):
        embedded=torch.cat([static,self.embedding(plants)],dim=-1)
        hidden=self.blocks(self.input(torch.cat([embedded,sequence.reshape(len(sequence),-1)],dim=-1)))
        # An unconstrained training output retains a gradient at negative logits.
        # Inference keeps PatchSolarExpert's nonnegative physical output clamp.
        return self.head(hidden).squeeze(-1)


class StableSolarArchitectureExpert(SolarArchitectureExpert):
    def network(self):
        network=StableSolarArchitectureNetwork(self.static_count,len(self.vocabulary),self.spec)
        if hasattr(self,"weights_numpy"):
            network.load_state_dict({k:torch.from_numpy(v.copy()) for k,v in self.weights_numpy.items()})
        return network
