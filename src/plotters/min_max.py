# src/plotters/function_fit.py
from .base import BasePlotter
from ..balancers.min_max import MinMaxLoadBalancer

class MinMaxPlotter(BasePlotter):
    def __init__(self, load_balancer: MinMaxLoadBalancer):
        super().__init__(load_balancer)
        self.balancer = load_balancer  # Store MinMaxLoadBalancer instance

    def run(self, *args, **kwargs) -> bool:
        self.create_lb_plot()
        return True
