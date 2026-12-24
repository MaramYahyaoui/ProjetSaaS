import os
from functools import lru_cache

import yaml
from flask import Blueprint, jsonify
from flask_swagger_ui import get_swaggerui_blueprint

SPEC_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "openapi.yaml")

bp = Blueprint("openapi", __name__)
swagger_ui = get_swaggerui_blueprint("/api/docs", "/api/openapi.json", config={"app_name": "LogMonitor SaaS API"})


@lru_cache(maxsize=1)
def load_spec():
    with open(SPEC_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


@bp.get("/api/openapi.json")
def openapi_json():
    return jsonify(load_spec())



# Dans la fenêtre « Choisir un fichier » de Swagger, on n'affiche que les types acceptés (CSV et JSON)
ACCEPT_SCRIPT = """<script>
(function () {
  var ACCEPT = ".csv,.json,text/csv,application/json,text/plain";
  function restrict() {
    document.querySelectorAll('input[type="file"]').forEach(function (input) {
      input.setAttribute("accept", ACCEPT);
    });
  }
  new MutationObserver(restrict).observe(document.documentElement, {childList: true, subtree: true});
  restrict();
})();
</script>
"""


@swagger_ui.after_request
def restrict_file_types(response):
    if response.mimetype == "text/html" and not response.direct_passthrough:
        html = response.get_data(as_text=True)
        if "</body>" in html:
            response.set_data(html.replace("</body>", ACCEPT_SCRIPT + "</body>", 1))
    return response