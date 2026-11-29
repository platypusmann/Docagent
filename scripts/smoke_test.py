import os
from dotenv import load_dotenv
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from openai import OpenAI
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
from azure.storage.blob import BlobServiceClient

load_dotenv()
credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)

SAMPLE_INVOICE_URL = (
    "https://raw.githubusercontent.com/Azure-Samples/cognitive-services-REST-api-samples/"
    "master/curl/form-recognizer/sample-invoice.pdf"
)


def check_models():
    token_provider = get_bearer_token_provider(
        credential, "https://cognitiveservices.azure.com/.default"
    )
    client = OpenAI(
        base_url=os.environ["AZURE_OPENAI_ENDPOINT"].rstrip("/") + "/",
        api_key=token_provider,
    )
    for deployment in [os.environ["TIER1_DEPLOYMENT"], os.environ["TIER2_DEPLOYMENT"]]:
        response = client.chat.completions.create(
            model=deployment,
            messages=[
                {
                    "role": "user",
                    "content": "Extract the invoice number and total as JSON: "
                    "Invoice INV-2041, total due 1,320.00 AUD",
                }
            ],
            reasoning_effort="minimal",
            max_completion_tokens=300,
        )
        usage = response.usage
        print(f"  {deployment}: {response.choices[0].message.content.strip()}")
        print(
            f"    tokens in {usage.prompt_tokens}, out {usage.completion_tokens}"
        )


def check_document_intelligence():
    client = DocumentIntelligenceClient(os.environ["DOCINTEL_ENDPOINT"], credential)
    poller = client.begin_analyze_document(
        "prebuilt-invoice", AnalyzeDocumentRequest(url_source=SAMPLE_INVOICE_URL)
    )
    result = poller.result()
    doc = result.documents[0]
    for name in ["VendorName", "InvoiceId", "InvoiceDate", "InvoiceTotal"]:
        field = doc.fields.get(name)
        if field:
            print(f"  {name}: {field.content}  (confidence {field.confidence:.2f})")
        else:
            print(f"  {name}: not found")


def check_storage():
    service = BlobServiceClient(os.environ["STORAGE_ACCOUNT_URL"], credential)
    container = service.get_container_client(os.environ["STORAGE_CONTAINER"])
    blob_name = "smoke-test.txt"
    container.upload_blob(blob_name, b"smoke test", overwrite=True)
    names = [b.name for b in container.list_blobs()]
    print(f"  uploaded and listed: {blob_name in names}")
    container.delete_blob(blob_name)
    print("  cleaned up test blob")


if __name__ == "__main__":
    checks = [
        ("Models (gpt-5-mini and gpt-5)", check_models),
        ("Document Intelligence (prebuilt-invoice)", check_document_intelligence),
        ("Blob Storage", check_storage),
    ]
    results = []
    for label, check in checks:
        print(f"\n{label}")
        try:
            check()
            results.append((label, "PASS"))
        except Exception as e:
            print(f"  ERROR: {type(e).__name__}: {e}")
            results.append((label, "FAIL"))

    print("\nSummary")
    for label, status in results:
        print(f"  {status}  {label}")