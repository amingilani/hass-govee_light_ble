#!/bin/sh
# fetch.sh [sku]: download a model's effect library from Govee, as the app
# does, into <sku>.json here (left out of git: it's Govee's). Only the model
# name is sent; playing the effects afterwards is all local (scene.py)
set -eu
sku=${1:-H70C5}
curl -sf -m 20 \
  -H 'AppVersion: 6.5.02' \
  -H 'User-Agent: GoveeHome/6.5.02 (com.ihoment.GoVeeSensor; build:2; iOS 17.0.0) Alamofire/5.6.4' \
  "https://app2.govee.com/appsku/v1/light-effect-libraries?sku=$sku" \
  -o "$(dirname "$0")/$sku.json"
echo "saved $sku.json"
