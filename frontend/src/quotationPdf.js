import { jsPDF } from 'jspdf'

const MARGIN = 38
const COLORS = {
  navy: [8, 43, 94],
  blue: [8, 151, 204],
  ink: [34, 49, 68],
  muted: [104, 120, 139],
  border: [221, 229, 237],
  pale: [244, 248, 252],
  white: [255, 255, 255],
  green: [40, 116, 77],
  amber: [160, 105, 18],
  red: [166, 57, 57],
}

function textValue(value, fallback = 'Not provided') {
  if (value == null || String(value).trim() === '') return fallback
  return String(value)
}

function formatCurrency(value) {
  if (value == null || value === '') return 'Not available'
  const amount = Number(value)
  return Number.isFinite(amount)
    ? new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(amount)
    : String(value)
}

function formatDate(value) {
  if (!value) return 'Not available'
  const raw = String(value)
  const normalized = raw.includes('T') ? raw : raw.replace(' ', 'T')
  const dateInput = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized)
    ? normalized
    : `${normalized}Z`
  const date = new Date(dateInput)
  return Number.isNaN(date.getTime())
    ? 'Not available'
    : date.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
}

function displayStatus(value) {
  if (!value) return 'Not reported'
  return String(value)
    .replace(/[_-]+/g, ' ')
    .toLowerCase()
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function wrappedText(pdf, value, width, maxLines = 2) {
  return pdf.splitTextToSize(textValue(value), width).slice(0, maxLines)
}

export function buildQuotationPdf(quote, routeInfo, brandAssets) {
  if (!brandAssets?.logo) {
    throw new Error('The AMFO logo asset is not available.')
  }

  const pdf = new jsPDF({ unit: 'pt', format: 'a4' })
  const pageWidth = pdf.internal.pageSize.getWidth()
  const pageHeight = pdf.internal.pageSize.getHeight()
  const contentWidth = pageWidth - MARGIN * 2
  const status = String(quote.canonicalStatus || quote.status || '').toUpperCase()
  const isApproved = status === 'APPROVED'
  const isRejected = ['REJECTED', 'CANCELLED'].includes(status)
  const statusLabel = isApproved
    ? 'APPROVED'
    : isRejected
      ? 'REJECTED'
      : 'PENDING REVIEW'
  const statusColor = isApproved ? COLORS.green : isRejected ? COLORS.red : COLORS.amber
  const quoteId = textValue(quote.id, 'Quotation')
  let cursorY = 0

  pdf.setProperties({
    title: `AMFO Freight Quotation ${quoteId}`,
    subject: `Freight quotation ${quoteId}`,
  })

  function drawStatusBadge(label, x, y, maxWidth = contentWidth) {
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(8)
    const badgeWidth = Math.min(pdf.getTextWidth(label) + 18, maxWidth)
    pdf.setFillColor(...statusColor)
    pdf.roundedRect(x, y, badgeWidth, 19, 9, 9, 'F')
    pdf.setTextColor(...COLORS.white)
    pdf.text(label, x + badgeWidth / 2, y + 13, { align: 'center' })
    return badgeWidth
  }

  function drawHeader(firstPage) {
    pdf.setFillColor(...COLORS.navy)
    pdf.rect(0, 0, pageWidth, 8, 'F')
    if (firstPage) {
      pdf.addImage(brandAssets.logo, 'PNG', MARGIN, 20, 218, 75, undefined, 'FAST')
      pdf.setFont('helvetica', 'bold')
      pdf.setFontSize(16)
      pdf.setTextColor(...COLORS.navy)
      pdf.text('FREIGHT QUOTATION', pageWidth - MARGIN, 39, { align: 'right' })
      pdf.setFont('helvetica', 'normal')
      pdf.setFontSize(9)
      pdf.setTextColor(...COLORS.muted)
      pdf.text(quoteId, pageWidth - MARGIN, 57, { align: 'right' })
      const badgeWidth = pdf.getTextWidth(statusLabel) + 18
      drawStatusBadge(statusLabel, pageWidth - MARGIN - badgeWidth, 68, badgeWidth)
      pdf.setDrawColor(...COLORS.border)
      pdf.setLineWidth(0.8)
      pdf.line(MARGIN, 106, pageWidth - MARGIN, 106)
      cursorY = 121
      return
    }

    pdf.addImage(brandAssets.logo, 'PNG', MARGIN, 16, 145, 50, undefined, 'FAST')
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(11)
    pdf.setTextColor(...COLORS.navy)
    pdf.text('FREIGHT QUOTATION - CONTINUED', pageWidth - MARGIN, 38, { align: 'right' })
    pdf.setFont('helvetica', 'normal')
    pdf.setFontSize(8)
    pdf.setTextColor(...COLORS.muted)
    pdf.text(quoteId, pageWidth - MARGIN, 54, { align: 'right' })
    pdf.setDrawColor(...COLORS.border)
    pdf.line(MARGIN, 77, pageWidth - MARGIN, 77)
    cursorY = 94
  }

  function ensureSpace(height) {
    if (cursorY + height > pageHeight - 61) {
      pdf.addPage()
      drawHeader(false)
    }
  }

  function drawSectionHeading(title) {
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(8)
    pdf.setTextColor(...COLORS.blue)
    pdf.text(title.toUpperCase(), MARGIN, cursorY)
    pdf.setDrawColor(...COLORS.border)
    pdf.setLineWidth(0.6)
    pdf.line(MARGIN, cursorY + 6, pageWidth - MARGIN, cursorY + 6)
    cursorY += 18
  }

  function drawMetadata() {
    const height = 48
    ensureSpace(height + 12)
    pdf.setFillColor(...COLORS.pale)
    pdf.roundedRect(MARGIN, cursorY, contentWidth, height, 5, 5, 'F')
    const firstX = MARGIN + 13
    const secondX = MARGIN + contentWidth * 0.43
    const thirdX = MARGIN + contentWidth * 0.71
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(7)
    pdf.setTextColor(...COLORS.muted)
    pdf.text('QUOTATION NUMBER', firstX, cursorY + 16)
    pdf.text('ISSUE DATE', secondX, cursorY + 16)
    pdf.text('STATUS', thirdX, cursorY + 16)
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(10)
    pdf.setTextColor(...COLORS.ink)
    pdf.text(quoteId, firstX, cursorY + 34)
    pdf.setFont('helvetica', 'normal')
    pdf.setFontSize(9)
    const issueDate = quote.createdAt
      ? formatDate(quote.createdAt)
      : textValue(quote.date, 'Not available')
    pdf.text(issueDate, secondX, cursorY + 34)
    drawStatusBadge(statusLabel, thirdX, cursorY + 22, pageWidth - MARGIN - thirdX)
    cursorY += height + 12
  }

  function drawCustomer() {
    const height = 66
    ensureSpace(height + 31)
    drawSectionHeading('Prepared for')
    pdf.setFillColor(...COLORS.white)
    pdf.setDrawColor(...COLORS.border)
    pdf.roundedRect(MARGIN, cursorY, contentWidth, height, 5, 5, 'FD')
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(11)
    pdf.setTextColor(...COLORS.ink)
    pdf.text(wrappedText(pdf, quote.company, contentWidth - 26, 2), MARGIN + 13, cursorY + 22)
    pdf.setFont('helvetica', 'normal')
    pdf.setFontSize(9)
    pdf.setTextColor(...COLORS.muted)
    pdf.text(wrappedText(pdf, quote.customerEmail, contentWidth - 26, 1), MARGIN + 13, cursorY + 53)
    cursorY += height + 13
  }

  function drawRoute() {
    const height = 96
    ensureSpace(height + 31)
    drawSectionHeading('Shipping lane')
    pdf.setFillColor(...COLORS.pale)
    pdf.setDrawColor(...COLORS.border)
    pdf.roundedRect(MARGIN, cursorY, contentWidth, height, 6, 6, 'FD')

    const leftX = MARGIN + 16
    const rightX = pageWidth - MARGIN - 16
    const laneY = cursorY + 48
    pdf.setDrawColor(...COLORS.blue)
    pdf.setLineWidth(1)
    pdf.line(leftX + 7, laneY, rightX - 7, laneY)
    pdf.setFillColor(...COLORS.white)
    pdf.setDrawColor(...COLORS.blue)
    pdf.circle(leftX + 7, laneY, 4, 'FD')
    pdf.circle(rightX - 7, laneY, 4, 'FD')

    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(7)
    pdf.setTextColor(...COLORS.muted)
    pdf.text('ORIGIN', leftX, cursorY + 17)
    pdf.text('DESTINATION', rightX, cursorY + 17, { align: 'right' })
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(10)
    pdf.setTextColor(...COLORS.ink)
    pdf.text(
      wrappedText(pdf, quote.originPort || quote.origin, contentWidth * 0.42, 2),
      leftX,
      cursorY + 32,
    )
    pdf.text(
      wrappedText(pdf, quote.destinationPort || quote.destination, contentWidth * 0.42, 2),
      rightX,
      cursorY + 32,
      { align: 'right' },
    )

    pdf.setFont('helvetica', 'normal')
    pdf.setFontSize(7.5)
    pdf.setTextColor(...COLORS.muted)
    const routeLabel = `Route ${textValue(quote.routeId)}  |  Carrier ${textValue(quote.carrier)}`
    pdf.text(wrappedText(pdf, routeLabel, contentWidth - 26, 1), MARGIN + 13, cursorY + 67)
    const distance = quote.distanceNm == null
      ? 'Distance not provided'
      : `${Number(quote.distanceNm).toLocaleString()} NM`
    const routeAssessment = displayStatus(routeInfo?.recommendation_type)
    const weather = quote.weather || {}
    const weatherAssessment = displayStatus(weather.weather_risk || weather.risk_level)
    const assessment = `${distance}  |  Route: ${routeAssessment}  |  Weather: ${weatherAssessment}`
    pdf.text(wrappedText(pdf, assessment, contentWidth - 26, 1), MARGIN + 13, cursorY + 84)
    cursorY += height + 13
  }

  function drawShipmentDetails() {
    const panelHeight = 91
    ensureSpace(panelHeight + 32)
    drawSectionHeading('Shipment details')
    const columnWidth = contentWidth / 3
    const rowHeight = panelHeight / 2
    pdf.setDrawColor(...COLORS.border)
    pdf.roundedRect(MARGIN, cursorY, contentWidth, panelHeight, 5, 5, 'S')
    for (let column = 1; column < 3; column += 1) {
      pdf.line(MARGIN + columnWidth * column, cursorY, MARGIN + columnWidth * column, cursorY + panelHeight)
    }
    pdf.line(MARGIN, cursorY + rowHeight, pageWidth - MARGIN, cursorY + rowHeight)

    const fields = [
      ['Cargo type', quote.cargo],
      ['HS code', quote.hsCode],
      ['Containers', quote.containers],
      ['Transit time', quote.transitDays == null ? null : `${quote.transitDays} days`],
      ['Transshipments', quote.transshipments],
      ['Customs status', quote.customsStatus],
    ]
    fields.forEach(([label, value], index) => {
      const column = index % 3
      const row = Math.floor(index / 3)
      const x = MARGIN + columnWidth * column + 11
      const y = cursorY + rowHeight * row
      pdf.setFont('helvetica', 'normal')
      pdf.setFontSize(7)
      pdf.setTextColor(...COLORS.muted)
      pdf.text(label.toUpperCase(), x, y + 14)
      pdf.setFont('helvetica', 'bold')
      pdf.setFontSize(9)
      pdf.setTextColor(...COLORS.ink)
      pdf.text(wrappedText(pdf, value, columnWidth - 20, 2), x, y + 31)
    })
    cursorY += panelHeight + 14
  }

  function drawPricing() {
    const panelHeight = 101
    ensureSpace(panelHeight + 35)
    drawSectionHeading('Quotation pricing')
    const headerHeight = 20
    const rowHeight = 25
    pdf.setFillColor(...COLORS.pale)
    pdf.roundedRect(MARGIN, cursorY, contentWidth, headerHeight, 4, 4, 'F')
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(7)
    pdf.setTextColor(...COLORS.muted)
    pdf.text('DESCRIPTION', MARGIN + 11, cursorY + 14)
    pdf.text('AMOUNT (USD)', pageWidth - MARGIN - 11, cursorY + 14, { align: 'right' })
    cursorY += headerHeight

    const pricingRows = [
      ['Base freight (all containers)', formatCurrency(quote.totalBaseFreight)],
      ['Additional charges', formatCurrency(quote.totalAdditionalCharges)],
    ]
    pricingRows.forEach(([label, amount]) => {
      pdf.setDrawColor(...COLORS.border)
      pdf.setLineWidth(0.45)
      pdf.line(MARGIN, cursorY + rowHeight, pageWidth - MARGIN, cursorY + rowHeight)
      pdf.setFont('helvetica', 'normal')
      pdf.setFontSize(9)
      pdf.setTextColor(...COLORS.ink)
      pdf.text(label, MARGIN + 11, cursorY + 16)
      pdf.text(amount, pageWidth - MARGIN - 11, cursorY + 16, { align: 'right' })
      cursorY += rowHeight
    })

    pdf.setFillColor(...COLORS.navy)
    pdf.roundedRect(MARGIN, cursorY, contentWidth, 34, 4, 4, 'F')
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(9)
    pdf.setTextColor(...COLORS.white)
    pdf.text('FINAL QUOTATION', MARGIN + 11, cursorY + 21)
    pdf.setFontSize(15)
    const finalAmount = quote.totalQuotation == null
      ? textValue(quote.amount, 'Pricing unavailable')
      : formatCurrency(quote.totalQuotation)
    pdf.text(finalAmount, pageWidth - MARGIN - 11, cursorY + 23, { align: 'right' })
    cursorY += 34 + Math.max(0, panelHeight - headerHeight - rowHeight * 2 - 34) + 13
  }

  function drawApproval() {
    const height = isApproved ? 85 : 53
    ensureSpace(height + 31)
    drawSectionHeading('Approval')
    pdf.setFillColor(...COLORS.white)
    pdf.setDrawColor(...COLORS.border)
    pdf.roundedRect(MARGIN, cursorY, contentWidth, height, 5, 5, 'FD')
    if (isApproved) {
      if (!brandAssets.signature || !brandAssets.seal) {
        throw new Error('Approved quotations require both the AMFO signature and seal assets.')
      }
      pdf.addImage(brandAssets.signature, 'PNG', MARGIN + 11, cursorY + 7, 142, 57, undefined, 'FAST')
      pdf.addImage(brandAssets.seal, 'PNG', pageWidth - MARGIN - 77, cursorY + 10, 64, 63, undefined, 'FAST')
      pdf.setFont('helvetica', 'bold')
      pdf.setFontSize(7)
      pdf.setTextColor(...COLORS.muted)
      pdf.text('AMFO ADMINISTRATION', MARGIN + 20, cursorY + 76)
      pdf.setFont('helvetica', 'bold')
      pdf.setFontSize(8)
      pdf.setTextColor(...COLORS.green)
      pdf.text('APPROVED', MARGIN + 165, cursorY + 24)
      const approvedDate = formatDate(quote.approvalRecordedAt)
      pdf.setFont('helvetica', 'normal')
      pdf.setFontSize(8)
      pdf.setTextColor(...COLORS.muted)
      if (approvedDate !== 'Not available') {
        pdf.text(`Approved on ${approvedDate}`, MARGIN + 165, cursorY + 41)
      }
    } else {
      pdf.setFont('helvetica', 'bold')
      pdf.setFontSize(9)
      pdf.setTextColor(...(isRejected ? COLORS.red : COLORS.amber))
      pdf.text(isRejected ? 'This quotation has not been approved.' : 'Administrator approval is pending.', MARGIN + 13, cursorY + 22)
      pdf.setFont('helvetica', 'normal')
      pdf.setFontSize(8)
      pdf.setTextColor(...COLORS.muted)
      pdf.text('No signature or company seal is applied to this quotation.', MARGIN + 13, cursorY + 39)
    }
    cursorY += height + 13
  }

  function drawFooter() {
    const pageCount = pdf.getNumberOfPages()
    for (let page = 1; page <= pageCount; page += 1) {
      pdf.setPage(page)
      pdf.setDrawColor(...COLORS.border)
      pdf.setLineWidth(0.6)
      pdf.line(MARGIN, pageHeight - 42, pageWidth - MARGIN, pageHeight - 42)
      pdf.setFont('helvetica', 'normal')
      pdf.setFontSize(7.5)
      pdf.setTextColor(...COLORS.muted)
      pdf.text('AMFO  |  Maritime Freight Pricing & Route Optimization', MARGIN, pageHeight - 26)
      pdf.text(`${quoteId}  |  Page ${page} of ${pageCount}`, pageWidth - MARGIN, pageHeight - 26, { align: 'right' })
      pdf.setFontSize(7)
      pdf.text('Freight quotation only - not an invoice or payment receipt.', MARGIN, pageHeight - 12)
    }
  }

  drawHeader(true)
  drawMetadata()
  drawCustomer()
  drawRoute()
  drawShipmentDetails()
  drawPricing()
  drawApproval()
  drawFooter()
  return pdf
}
