from hcloudpolicydesk.ingest import chunk_document, department_for, load_policy_chunks
from hcloudpolicydesk.text_utils import extract_numbers


def test_every_chunk_is_tagged(settings):
    chunks = load_policy_chunks(settings)
    assert len(chunks) >= 20
    for c in chunks:
        assert c.metadata["department"] in {"HR", "Finance", "IT Support"}
        assert c.metadata["source"].endswith(".pdf")
        assert c.metadata["section"]
        assert len(c.text) <= settings.chunk_size + 120   # header + body


def test_department_mapping():
    assert department_for("HR_Policy.pdf") == "HR"
    assert department_for("Travel_Policy.pdf") == "Finance"
    assert department_for("IT_Support_Guide.pdf") == "IT Support"
    assert department_for("Finance_Procurement_2027.pdf") == "Finance"


def test_wrapped_lines_and_bullets_are_cleaned():
    raw = ("Acme Travel Policy\nFictional company policy.\nMeals\nA daily meal allowance of 75 dollars applies while\n"
           "traveling on business.\nTransportation\nThe following are reimbursable:\n\x7f\nEconomy class airfare.\n")
    chunks = chunk_document("Travel_Policy.pdf", raw)
    texts = " ".join(c.text for c in chunks)
    assert "applies while traveling on business." in texts
    assert "- Economy class airfare." in texts
    assert {c.metadata["section"] for c in chunks} == {"Meals", "Transportation"}


def test_long_sections_are_split_with_overlap(settings):
    body = " ".join(f"Sentence number {i} about the vacation rules." for i in range(80))
    raw = f"Big HR Policy\nFictional company policy.\nVacation leave\n{body}\n"
    chunks = chunk_document("HR_Policy.pdf", raw, settings)
    assert len(chunks) > 1
    assert all(len(c.text) <= settings.chunk_size + 60 for c in chunks)


def test_retriever_filters_by_department(retriever):
    for dept in ("HR", "Finance", "IT Support"):
        docs = retriever.retrieve("password vacation hotel", dept)
        assert docs and all(d.department == dept for d in docs)


def test_retrieval_finds_right_section(retriever):
    cases = {
        ("What mileage rate applies to driving my own car?", "Finance"): "Transportation",
        ("Can I carry over unused sick days?", "HR"): "Sick leave",
        ("The shared printer is offline.", "IT Support"): "Printers",
        ("Is my client dinner receipt reimbursable?", "Finance"): "Client meals",
    }
    for (q, dept), section in cases.items():
        assert section in [d.section for d in retriever.retrieve(q, dept)[:2]], q


def test_extract_numbers():
    assert extract_numbers("up to 1,000 dollars, 0.61 per km and $420") == [1000.0, 0.61, 420.0]
