"""Gera flows/Clipagem_Sob_Demanda_Chat.json a partir do código em src/.

O componente "Ferramentas de Clipagem" do Langflow é o motor (src/motor.py) seguido da
classe do componente (src/ferramentas_clipagem.py), num único bloco de código.

Uso (com o pacote lfx instalado: pip install lfx langchain-core):
    python tools/gerar_fluxo.py
"""
import copy
import json
import pathlib
import re
import uuid

from lfx.custom.utils import create_component_template
from lfx.graph.flow_builder import add_component, add_connection, configure_component, empty_flow, layout_flow
from lfx.graph.flow_builder.builder import load_local_registry
from lfx.graph.flow_builder.component import sync_dropdown_selected_outputs

RAIZ = pathlib.Path(__file__).resolve().parent.parent
SRC = RAIZ / "src"


def ler_prompt() -> str:
    texto = (SRC / "prompt_clipador.md").read_text(encoding="utf-8")
    return re.search(r"```text\n(.*?)\n```", texto, re.S).group(1)


def main():
    reg = copy.deepcopy(load_local_registry())
    codigo = ((SRC / "motor.py").read_text(encoding="utf-8")
              + "\n\n# ======================= componente =======================\n"
              + (SRC / "ferramentas_clipagem.py").read_text(encoding="utf-8"))
    tpl, _ = create_component_template({"code": codigo, "output_types": []})
    for o in tpl["outputs"]:
        o["types"], o["selected"], o["tool_mode"] = ["Tool"], "Tool", False
    tpl["custom"], tpl["category"] = True, "custom"
    reg["FerramentasClipagem"] = tpl

    flow = empty_flow("Clipagem Sob Demanda (Chat)")
    add_component(flow, "ChatInput", reg, component_id="ChatInput-01")
    add_component(flow, "Agent", reg, component_id="Agent-Clipador02")
    configure_component(flow, "Agent-Clipador02", {
        "system_prompt": ler_prompt(), "n_messages": 30,
        "add_current_date_tool": False, "add_calculator_tool": False, "max_iterations": 12,
    })
    agente = next(n for n in flow["data"]["nodes"] if n["id"] == "Agent-Clipador02")
    agente["data"]["node"]["template"]["model"]["value"] = json.loads(
        (RAIZ / "tools" / "modelo_gemini.json").read_text(encoding="utf-8"))
    agente["data"]["node"]["display_name"] = "Clipador (Agente Gemini)"
    add_component(flow, "FerramentasClipagem", reg, component_id="Ferramentas-03")
    add_component(flow, "ChatOutput", reg, component_id="ChatOutput-04")
    add_connection(flow, "ChatInput-01", "message", "Agent-Clipador02", "input_value")
    add_connection(flow, "Ferramentas-03", "ferramentas", "Agent-Clipador02", "tools")
    add_connection(flow, "Agent-Clipador02", "response", "ChatOutput-04", "input_value")
    sync_dropdown_selected_outputs(flow)
    layout_flow(flow)
    flow.update({
        "name": "Clipagem Sob Demanda (Chat)",
        "description": "Agente conversacional de clipagem: pede-se tema, jornais e data no chat e recebe-se "
                       "um PDF com o print e o link de cada matéria. Rejeita datas futuras.",
        "endpoint_name": "clipagem-sob-demanda", "id": str(uuid.uuid4()), "is_component": False,
    })
    destino = RAIZ / "flows" / "Clipagem_Sob_Demanda_Chat.json"
    destino.write_text(json.dumps(flow, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Fluxo gerado: {destino}")


if __name__ == "__main__":
    main()
