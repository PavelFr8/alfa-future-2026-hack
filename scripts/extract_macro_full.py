import os
import base64
from pathlib import Path
import requests
from pypdf import PdfReader
from io import BytesIO
from PIL import Image

API_KEY = os.environ.get("LLM_API_KEY")
BASE_URL = os.environ.get("LLM_BASE_URL", "https://railway.app").rstrip('/')

VISION_MODEL = "qwen/qwen3-vl-30b-a3b-instruct"

def encode_image(image_bytes):
    return base64.b64encode(image_bytes).decode('utf-8')

def process_all_materials():
    pdf_dir = Path("artifacts/case")
    output_path = Path("data/processed/macro_alpha.txt")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json"
    }
    
    final_content = []
    
    for pdf_path in pdf_dir.glob("*.pdf"):
        print(f"Обработка документов: {pdf_path.name}")
        reader = PdfReader(pdf_path)
        final_content.append(f"\n\nНачало документа: {pdf_path.stem}\n")
        
        for page_num, page in enumerate(reader.pages):
            final_content.append(f"\nДокумент: {pdf_path.stem} | Страница {page_num + 1}")
            
            # 1. Извлекаем стандартный печатный текст страницы
            page_text = page.extract_text()
            if page_text and page_text.strip():
                final_content.append("\n[Печатный текст страницы]:")
                final_content.append(page_text.strip())
            
            # 2. Извлекаем все изображения/графики
            for img_idx, image_file_object in enumerate(page.images):
                print(f"Найдено изображение на стр. {page_num + 1}")
                try:
                    img = Image.open(BytesIO(image_file_object.data))
                    img.thumbnail((1024, 1024))
                    buffer = BytesIO()
                    img.save(buffer, format="PNG", optimize=True)
                    base64_image = encode_image(buffer.getvalue())
                    
                    payload = {
                        "model": VISION_MODEL,
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {
                                        "type": "text",
                                        "text": (
                                            "Перед тобой элемент макроэкономического отчета Альфа-Банка. "
                                            "Здесь могут быть изображены один или несколько графиков, диаграмм, а также таблицы. "
                                            "Внимательно изучи все визуальные элементы на изображении. "
                                            "Сделай подробную текстовую выжимку: для каждого графика или таблицы укажи название, "
                                            "ключевые показатели, точные цифры, подписи на осях и зафиксированные аналитиками тренды. "
                                            "Если на картинке несколько графиков, разбери каждый из них отдельно."
                                        )
                                    },
                                    {
                                        "type": "image_url",
                                        "image_url": {
                                            "url": f"data:image/png;base64,{base64_image}"
                                        }
                                    }
                                ]
                            }
                        ]
                    }
                    
                    endpoint = f"{BASE_URL}/chat/completions"
                    response = requests.post(endpoint, headers=headers, json=payload, timeout=90)
                    
                    if response.status_code != 200:
                        print(f"Ошибка шлюза ({response.status_code}): {response.text[:200]}")
                        continue
                        
                    description = response.json()["choices"][0]["message"]["content"]
                    final_content.append(f"\n[графики со страницы {page_num + 1}]:\n{description.strip()}")
                    print(f" График успешно оцифрован моделью Qwen-VL!")
                except Exception as e:
                    print(f"Ошибка распознавания графики: {e}")
                    
        final_content.append(f"\nКонец документа: {pdf_path.stem}\n")
        
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(final_content))
    print(f"Текст и графики объединены в: {output_path}")

if __name__ == "__main__":
    process_all_materials()
