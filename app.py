import streamlit as st
import cv2
import numpy as np
import easyocr
import re
import pandas as pd
from datetime import datetime

st.set_page_config(page_title="Controle de Estoque Lions", layout="centered")

@st.cache_resource
def load_ocr():
    return easyocr.Reader(['pt', 'en'], gpu=False)

reader = load_ocr()

if "estoque" not in st.session_state:
    st.session_state.estoque = pd.DataFrame([
        {"Placa": "ABC1D23", "Modelo": "Onix 1.0", "Local": "Pátio", "Atualizado": "2026-08-20 10:00"},
        {"Placa": "XYZ9876", "Modelo": "Corolla XEi", "Local": "Frente de Loja", "Atualizado": "2026-08-21 14:30"}
    ])

def formatar_placa(texto):
 
    texto_limpo = re.sub(r'[^A-Z0-9]', '', texto.upper())

    padrao_mercosul = re.findall(r'[A-Z]{3}[0-9][A-Z0-9][0-9]{2}', texto_limpo)
    padrao_antigo = re.findall(r'[A-Z]{3}[0-9]{4}', texto_limpo)
    
    if padrao_mercosul:
        return padrao_mercosul[0]
    elif padrao_antigo:
        return padrao_antigo[0]
    return None

st.title("🚗 Controle de Estoque - Lions")
st.subheader("Escaneie a placa para atualizar a localização")

imagem_camera = st.camera_input("Tire uma foto da placa do veículo")

if imagem_camera is not None:
  
    bytes_data = imagem_camera.getvalue()
    cv2_img = cv2.imdecode(np.frombuffer(bytes_data, np.uint8), cv2.IMREAD_COLOR)

    gray = cv2.cvtColor(cv2_img, cv2.COLOR_BGR2GRAY)
    
    with st.spinner("Processando imagem e lendo placa..."):

        resultados = reader.readtext(gray)
        
        placa_detectada = None
        for (bbox, texto, probabilidade) in resultados:
            placa_validada = formatar_placa(texto)
            if placa_validada:
                placa_detectada = placa_validada
                break

    if placa_detectada:
        st.success(f"**Placa Reconhecida:** `{placa_detectada}`")

        df = st.session_state.estoque
        veiculo_existente = df[df["Placa"] == placa_detectada]
        
        local_atual = veiculo_existente["Local"].values[0] if not veiculo_existente.empty else "Não cadastrado"
        st.info(f"**Status Atual:** {local_atual}")

        with st.form("atualizar_local"):
            novo_modelo = st.text_input("Modelo/Marca", value=veiculo_existente["Modelo"].values[0] if not veiculo_existente.empty else "")
            novo_local = st.selectbox("Selecione a Nova Localização", ["Frente de Loja", "Pátio", "Lava-Jato"])
            btn_salvar = st.form_submit_button("Atualizar Estoque")

            if btn_salvar:
                agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                if not veiculo_existente.empty:
                    df.loc[df["Placa"] == placa_detectada, ["Local", "Modelo", "Atualizado"]] = [novo_local, novo_modelo, agora]
                else:
                    novo_registro = pd.DataFrame([{"Placa": placa_detectada, "Modelo": novo_modelo, "Local": novo_local, "Atualizado": agora}])
                    st.session_state.estoque = pd.concat([df, novo_registro], ignore_index=True)
                
                st.success(f"Veículo `{placa_detectada}` movido para **{novo_local}** com sucesso!")
                st.rerun()
    else:
        st.warning("Não foi possível identificar o padrão de uma placa válida na foto. Tente aproximar mais a câmera.")

st.divider()
st.subheader("📋 Estoque Atual")
st.dataframe(st.session_state.estoque, use_container_width=True)