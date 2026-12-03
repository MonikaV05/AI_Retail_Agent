# NIKEE AI Retail Agent

A Streamlit-based sneaker retail demo with product browsing, search, product details, wishlist, cart, demo checkout, and an AI shopping assistant powered by Groq.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

Set `GROQ_API_KEY` in your environment to enable the AI shopper. The storefront and catalogue can still be explored without it.

## Deploy on Render

Create a **Web Service** connected to this repository.

- Runtime: Python 3
- Build command: `pip install -r requirements.txt`
- Start command: `streamlit run app.py --server.address 0.0.0.0 --server.port $PORT`
- Root directory: leave blank
- Add environment variable `GROQ_API_KEY` with your own Groq API key (optional; required for AI chat).

The original Colab notebook is retained in this repository. The deployment runs `app.py`, not the notebook.

## Notes

- Checkout is a demonstration flow only; it does not collect payment or place real orders.
- Catalogue ratings, review counts, sizes and stock include demo data, as described in the notebook.
- Product images are loaded from local `nikee_assets/` files when available; otherwise the app uses its built-in image fallback and browser-loaded product image links.
