"""Portable long-context GRU, TCN, MLP and residual-network solar experts."""
import torch
from torch import nn

from scripts.solar_patch_transformer import PatchSolarExpert


class ResidualDenseBlock(nn.Module):
    def __init__(self,width,dropout):
        super().__init__()
        self.layers=nn.Sequential(nn.LayerNorm(width),nn.Linear(width,width*2),nn.ReLU(),
            nn.Dropout(dropout),nn.Linear(width*2,width))

    def forward(self,value):
        return value+self.layers(value)


class SolarArchitectureNetwork(nn.Module):
    def __init__(self,static_count,plants,spec):
        super().__init__()
        self.kind,self.width=spec["architecture"],spec.get("width",64)
        width=self.width
        self.embedding=nn.Embedding(plants+1,8)
        drop=spec.get("dropout",.1)
        if self.kind in {"mlp","resnet"}:
            self.input=nn.Sequential(nn.Linear(static_count+8+24*26,width),nn.ReLU())
            self.blocks=nn.Sequential(*([ResidualDenseBlock(width,drop) for _ in range(3)] if self.kind=="resnet"
                else [nn.Linear(width,width),nn.ReLU(),nn.Dropout(drop),nn.Linear(width,width),nn.ReLU()]))
            self.head=nn.Linear(width,1)
        else:
            self.static=nn.Sequential(nn.Linear(static_count+8,width),nn.ReLU(),nn.Dropout(drop))
            if self.kind=="gru":
                self.sequence_input=nn.Linear(26,width*3)
                self.recurrent=nn.Linear(width,width*3)
            elif self.kind=="tcn":
                self.convolutions=nn.ModuleList([nn.Conv1d(26 if i==0 else width,width,3,dilation=2**i) for i in range(4)])
            else:
                raise ValueError("Unknown solar architecture")
            self.head=nn.Sequential(nn.Linear(width*2,width),nn.ReLU(),nn.Dropout(drop),nn.Linear(width,1))

    def forward(self,sequence,static,plants):
        embedded=torch.cat([static,self.embedding(plants)],dim=-1)
        if self.kind in {"mlp","resnet"}:
            hidden=self.blocks(self.input(torch.cat([embedded,sequence.reshape(len(sequence),-1)],dim=-1)))
            return nn.functional.softplus(self.head(hidden)).squeeze(-1)
        if self.kind=="gru":
            projected=self.sequence_input(sequence)
            hidden=torch.zeros((len(sequence),self.width),device=sequence.device)
            for step in range(24):
                ir,iz,inn=projected[:,step].chunk(3,dim=-1)
                hr,hz,hn=self.recurrent(hidden).chunk(3,dim=-1)
                reset,update=torch.sigmoid(ir+hr),torch.sigmoid(iz+hz)
                hidden=(1-update)*torch.tanh(inn+reset*hn)+update*hidden
        else:
            values=sequence.transpose(1,2)
            for i,layer in enumerate(self.convolutions):
                values=torch.relu(layer(nn.functional.pad(values,(2*(2**i),0))))
            hidden=values[:,:,-1]
        return nn.functional.softplus(self.head(torch.cat([hidden,self.static(embedded)],dim=-1))).squeeze(-1)


class SolarArchitectureExpert(PatchSolarExpert):
    def network(self):
        network=SolarArchitectureNetwork(self.static_count,len(self.vocabulary),self.spec)
        if hasattr(self,"weights_numpy"):
            network.load_state_dict({k:torch.from_numpy(v.copy()) for k,v in self.weights_numpy.items()})
        return network
