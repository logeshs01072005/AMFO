import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { buildQuotationPdf } from './quotationPdf.js'

function loadAsset(name) {
  const path = fileURLToPath(new URL(`./assets/${name}`, import.meta.url))
  return `data:image/png;base64,${readFileSync(path).toString('base64')}`
}

const brandAssets = {
  logo: loadAsset('amfo-logo.png'),
  seal: loadAsset('amfo-seal.png'),
  signature: loadAsset('amfo-signature.png'),
}

function sampleQuote(status) {
  return {
    id: 'Q-0042',
    canonicalStatus: status,
    status,
    company: 'Logesh s',
    customerEmail: 'customer@example.com',
    routeId: 'R-0042',
    origin: 'Doha',
    destination: 'Dar es Salaam',
    originPort: 'Doha',
    destinationPort: 'Dar es Salaam',
    cargo: 'Electronics',
    hsCode: '854231',
    containers: 1,
    transitDays: 18,
    transshipments: 1,
    distanceNm: 7468,
    carrier: 'AMFO sample carrier',
    customsStatus: 'Valid',
    weather: { weather_risk: 'LOW' },
    pricing: { demand_factor: 1.15 },
    totalBaseFreight: 3460,
    totalAdditionalCharges: 320,
    totalCost: 3780,
    totalQuotation: 4148.78,
    amount: '$4,148.78',
    createdAt: '2026-03-07 09:00:00',
    approvalRecordedAt: status === 'APPROVED' ? '2026-03-07 12:00:00' : null,
  }
}

function imageCount(pdfContent) {
  return (pdfContent.match(/\/Subtype \/Image/g) || []).length
}

function readableContent(pdf) {
  return pdf.output().replace(/\\([()\\])/g, '$1')
}

test('approved quotations include clear totals, approval status, signature, and seal', () => {
  const pdf = buildQuotationPdf(sampleQuote('APPROVED'), { recommendation_type: 'Recommended' }, brandAssets)
  const content = readableContent(pdf)

  assert.equal(pdf.getNumberOfPages(), 1)
  assert.match(content, /FREIGHT QUOTATION/)
  assert.match(content, /Q-0042/)
  assert.match(content, /Base freight \(all containers\)/)
  assert.match(content, /Additional charges/)
  assert.doesNotMatch(content, /incl\. demand/)
  assert.match(content, /\$4,148\.78/)
  assert.match(content, /APPROVED/)
  assert.match(content, /AMFO ADMINISTRATION/)
  assert.doesNotMatch(content, /Founder & Developer/)
  assert.equal((content.match(/FINAL QUOTATION/g) || []).length, 1)
  assert.equal(imageCount(content), 3)
  assert.doesNotMatch(content, /NOT CONFIGURED/)
})

test('pending quotations do not embed the signature or seal', () => {
  const pdf = buildQuotationPdf(sampleQuote('PENDING_APPROVAL'), null, brandAssets)
  const content = readableContent(pdf)

  assert.equal(pdf.getNumberOfPages(), 1)
  assert.match(content, /PENDING REVIEW/)
  assert.match(content, /Administrator approval is pending/)
  assert.match(content, /No signature or company seal is applied/)
  assert.equal(imageCount(content), 1)
})

test('approved quotations fail clearly if either authorization asset is unavailable', () => {
  assert.throws(
    () => buildQuotationPdf(sampleQuote('APPROVED'), null, { logo: brandAssets.logo }),
    /require both the AMFO signature and seal assets/,
  )
})

test('approval date is omitted when the quotation has no recorded approval date', () => {
  const quote = sampleQuote('APPROVED')
  quote.approvalRecordedAt = null
  quote.approvedAt = quote.createdAt
  const content = readableContent(buildQuotationPdf(quote, null, brandAssets))

  assert.doesNotMatch(content, /Approved on/)
})
