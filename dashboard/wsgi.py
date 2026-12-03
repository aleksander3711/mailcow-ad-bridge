import os
from bridge.cli import build
from bridge.core import load_config
from bridge.web import create_app
config = load_config(os.environ['BRIDGE_CONFIG'])
app = create_app(config, build(config))
