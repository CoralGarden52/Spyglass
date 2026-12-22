"""Pricing facts survive HTML extraction without running scripts or inventing values."""

from app.agent.tools.fetch import extract_readable_text


def test_nested_json_ld_offers_preserve_product_currency_and_billing_conditions():
    html = """<html><script type="application/ld+json">{
      "@context":"https://schema.org", "@type":"SoftwareApplication", "name":"Alpha",
      "offers":[{"@type":"Offer", "name":"Team", "price":"20", "priceCurrency":"USD",
        "priceSpecification":{"@type":"UnitPriceSpecification", "price":"20",
          "priceCurrency":"USD", "unitText":"seat/month", "billingDuration":"P1M"}}]
    }</script><script>secretApplicationState = { price: 999 };</script>
    <nav><img src="/logo">Navigation</nav><main><h1>Alpha Team</h1>
    <table><tr><th>Annual commitment</th><td>Minimum 5 seats</td></tr></table></main></html>"""
    text = extract_readable_text(html)
    assert '"product":"Alpha"' in text
    assert '"priceCurrency":"USD"' in text
    assert '"price":"20"' in text
    assert '"unitText":"seat/month"' in text
    assert '"billingDuration":"P1M"' in text
    assert "Minimum 5 seats" in text
    assert "Navigation" not in text
    assert "999" not in text


def test_malformed_structured_offer_does_not_discard_visible_price_or_exceed_limit():
    html = '<script type="application/ld+json">broken</script><main>USD 29 per month</main>'
    assert extract_readable_text(html) == "USD 29 per month"
    assert len(extract_readable_text(html, limit=10)) == 10
