import base64
import os
import sys

from nacl.public import PrivateKey

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
_sk = PrivateKey.generate()
os.environ["GATEWAY_PRIVATE_KEY"] = base64.b64encode(bytes(_sk)).decode()
os.environ["GATEWAY_SECRET"] = "t" * 40
PUBLIC_KEY = bytes(_sk.public_key)
