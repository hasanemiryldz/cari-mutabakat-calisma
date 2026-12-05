"""Render PDF pages locally without relying on a browser PDF plug-in."""
import base64
from io import BytesIO
import math
from threading import Lock

import pypdfium2 as pdfium

_RENDER_LOCK=Lock()


def render(data,page_number):
    with _RENDER_LOCK:
        try:
            document=pdfium.PdfDocument(data)
        except (pdfium.PdfiumError,ValueError) as exc:
            raise ValueError("PDF önizlenemedi. Şifre korumasını veya dosyayı kontrol edin. Özgün PDF indirilebilir.") from exc
        try:
            count=len(document)
            if not 1<=page_number<=count:
                raise ValueError("PDF sayfası bulunamadı.")
            page=document[page_number-1]
            try:
                width,height=page.get_size()
                if not all(math.isfinite(v) and v>0 for v in (width,height)):
                    raise ValueError("PDF sayfa boyutu okunamadı.")
                bitmap=page.render(scale=min(1.8,1350/max(width,height)))
                try:
                    buffer=BytesIO()
                    bitmap.to_pil().save(buffer,"PNG")
                    return {"page":page_number,"pages":count,"image":base64.b64encode(buffer.getvalue()).decode()}
                finally:
                    bitmap.close()
            finally:
                page.close()
        except pdfium.PdfiumError as exc:
            raise ValueError("PDF sayfası önizlenemedi. Özgün PDF indirilebilir.") from exc
        finally:
            document.close()

