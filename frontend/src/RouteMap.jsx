import { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { NoRouteError, seaRoute, SnapFailedError } from 'searoute-ts'
import { DEFAULT_MARNET } from 'searoute-ts/marnet-50km'

const PORT_COORDINATES = {
  alexandria: [31.1975, 29.8984],
  antwerp: [51.2637, 4.3841],
  bangkok: [13.6992, 100.5715],
  barcelona: [41.3431, 2.1669],
  buenosaires: [-34.602, -58.364],
  busan: [35.1028, 129.0403],
  capeTown: [-33.906, 18.436],
  cartagena: [10.33, -75.52],
  chennai: [13.096, 80.2921],
  colombo: [6.9497, 79.8428],
  dammam: [26.47, 50.2],
  darEsSalaam: [-6.82, 39.29],
  doha: [25.29, 51.55],
  dubai: [25.27, 55.28],
  durban: [-29.87, 31.04],
  ennore: [13.2735, 80.328],
  felixstowe: [51.956, 1.31],
  gdansk: [54.4, 18.67],
  genoa: [44.407, 8.925],
  haldia: [22.0253, 88.0583],
  hamburg: [53.53, 9.96],
  hongKong: [22.31, 114.11],
  houston: [29.73, -95.02],
  hoChiMinhCity: [10.77, 106.7],
  jakarta: [-6.104, 106.88],
  jebelAli: [24.9857, 55.0273],
  jeddah: [21.457, 39.16],
  kandla: [23.0333, 70.2167],
  kaohsiung: [22.62, 120.27],
  kochi: [9.97, 76.25],
  kolkata: [22.55, 88.31],
  kuwait: [29.35, 47.94],
  lagos: [6.43, 3.37],
  leHavre: [49.48, 0.12],
  londonGateway: [51.95, 0.71],
  losAngeles: [33.7405, -118.2775],
  manila: [14.59, 120.96],
  mangalore: [12.92, 74.83],
  manzanillo: [19.0538, -104.3158],
  marseille: [43.34, 5.34],
  mombasa: [-4.0435, 39.6682],
  mundra: [22.74, 69.7],
  mumbai: [18.95, 72.84],
  muscat: [23.62, 58.56],
  newYork: [40.68, -74.04],
  nhavaSheva: [18.95, 72.95],
  paradip: [20.27, 86.7],
  portKlang: [3.0009, 101.405],
  portSaid: [31.2653, 32.3019],
  piraeus: [37.942, 23.6465],
  qingdao: [36.08, 120.32],
  rotterdam: [51.95, 4.14],
  salalah: [16.95, 54],
  santos: [-23.9608, -46.3336],
  shanghai: [31.23, 121.49],
  singapore: [1.26, 103.84],
  sohar: [24.51, 56.63],
  tokyo: [35.61, 139.79],
  tema: [5.63, 0],
  tuticorin: [8.76, 78.18],
  valencia: [39.45, -0.32],
  vancouver: [49.29, -123.11],
  visakhapatnam: [17.69, 83.29],
  yokohama: [35.45, 139.65],
}

function normalizeLocation(location) {
  return String(location || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]/gi, '')
    .toLowerCase()
}

const LOCATION_ALIASES = {
  gnoa: 'genoa',
}

function getEnglishLocationName(location) {
  const name = String(location || '').trim()
  return normalizeLocation(name) === 'gnoa' ? 'Genoa' : name
}

function getCoordinates(location) {
  const normalized = normalizeLocation(location)
  const alias = LOCATION_ALIASES[normalized] || normalized
  const coordinateKey = Object.keys(PORT_COORDINATES).find(
    (key) => normalizeLocation(key) === normalizeLocation(alias),
  )
  return coordinateKey ? PORT_COORDINATES[coordinateKey] : null
}

function longitudeNear(longitude, referenceLongitude) {
  return referenceLongitude + ((((longitude - referenceLongitude) + 540) % 360) - 180)
}

function coordinateDistanceSquared(point, reference) {
  const longitudeDelta = longitudeNear(point[1], reference[1]) - reference[1]
  const latitudeDelta = point[0] - reference[0]
  return latitudeDelta ** 2 + longitudeDelta ** 2
}

const MAX_ROUTE_SNAP_DISTANCE_KM = 250
const SEA_ROUTE_CACHE = new Map()

function getSeaRouteSegments(originCoordinates, destinationCoordinates) {
  const cacheKey = [originCoordinates, destinationCoordinates]
    .map((point) => point.map((coordinate) => coordinate.toFixed(5)).join(','))
    .join('|')
  if (SEA_ROUTE_CACHE.has(cacheKey)) return SEA_ROUTE_CACHE.get(cacheKey)

  try {
    const route = seaRoute(
      [originCoordinates[1], originCoordinates[0]],
      [destinationCoordinates[1], destinationCoordinates[0]],
      {
        antimeridian: 'split',
        maxSnapDistanceKm: MAX_ROUTE_SNAP_DISTANCE_KM,
        network: DEFAULT_MARNET,
      },
    )
    if (route.geometry.type !== 'MultiLineString') {
      throw new Error('The maritime network returned an unsupported route geometry.')
    }

    let segments = route.geometry.coordinates
      .filter((segment) => segment.length > 1)
      .map((segment) => segment.map(([longitude, latitude]) => [latitude, longitude]))
    if (!segments.length) {
      throw new NoRouteError('The maritime network returned no usable route geometry.')
    }

    const firstPoint = segments[0][0]
    const lastSegment = segments[segments.length - 1]
    const lastPoint = lastSegment[lastSegment.length - 1]
    const forwardDistance = coordinateDistanceSquared(firstPoint, originCoordinates)
      + coordinateDistanceSquared(lastPoint, destinationCoordinates)
    const reverseDistance = coordinateDistanceSquared(firstPoint, destinationCoordinates)
      + coordinateDistanceSquared(lastPoint, originCoordinates)
    if (reverseDistance < forwardDistance) {
      segments = segments.reverse().map((segment) => segment.reverse())
    }

    segments[0].unshift(originCoordinates)
    segments[segments.length - 1].push(destinationCoordinates)

    const result = { segments, error: '' }
    SEA_ROUTE_CACHE.set(cacheKey, result)
    return result
  } catch (error) {
    if (!(error instanceof NoRouteError) && !(error instanceof SnapFailedError)) throw error
    const result = { segments: [], error: error.message }
    SEA_ROUTE_CACHE.set(cacheKey, result)
    return result
  }
}

function buildRouteLanes(routes) {
  const lanes = new Map()
  routes.forEach((route) => {
    const originCoordinates = getCoordinates(route.origin)
    const destinationCoordinates = getCoordinates(route.destination)
    const origin = getEnglishLocationName(route.origin)
    const destination = getEnglishLocationName(route.destination)
    const hasCoordinates = Boolean(originCoordinates && destinationCoordinates)
    const pointKey = hasCoordinates
      ? [originCoordinates, destinationCoordinates]
        .map((point) => point.map((coordinate) => coordinate.toFixed(3)).join(','))
        .join('|')
      : JSON.stringify([normalizeLocation(origin), normalizeLocation(destination)])
    const lane = lanes.get(pointKey) || {
      origin,
      destination,
      ...(hasCoordinates
        ? getSeaRouteSegments(originCoordinates, destinationCoordinates)
        : { segments: [], error: '' }),
      hasCoordinates,
      routes: [],
    }
    lane.routes.push(route)
    lanes.set(pointKey, lane)
  })

  return [...lanes.values()]
}

function addRouteConnections(routeLayers, lanes, selectedRouteId) {
  const focusedLane = lanes.find((lane) =>
    lane.routes.some((route) => route.route_id === selectedRouteId),
  )
  const visibleLanes = focusedLane ? [focusedLane] : lanes

  visibleLanes.forEach((lane) => {
    if (!lane.segments.length) return
    const highlighted = lane.routes.some(
      (route) => route.route_id === selectedRouteId,
    )
    const tooltip = `Origin: ${lane.origin} → Destination: ${lane.destination}`
    lane.segments.forEach((segment, index) => {
      const line = L.polyline(segment, {
        color: highlighted ? '#087f8c' : '#438c98',
        opacity: highlighted ? 0.95 : 0.45,
        weight: highlighted ? 4 : 2,
        lineCap: 'round',
        lineJoin: 'round',
        smoothFactor: 1,
      })
      if (index === 0) {
        line.bindTooltip(tooltip, {
          className: 'route-lane-label',
          direction: 'center',
          permanent: lanes.length <= 3,
        })
      }
      line.addTo(routeLayers)

      const arrowIndex = Math.floor(segment.length / 2)
      const previousPoint = L.CRS.EPSG3857.project(
        L.latLng(segment[Math.max(0, arrowIndex - 1)]),
      )
      const nextPoint = L.CRS.EPSG3857.project(
        L.latLng(segment[Math.min(segment.length - 1, arrowIndex + 1)]),
      )
      const angle = Math.atan2(previousPoint.y - nextPoint.y, nextPoint.x - previousPoint.x)
        * (180 / Math.PI)
      const arrow = L.marker(segment[arrowIndex], {
        icon: L.divIcon({
          className: 'route-direction-icon',
          html: `<span class="route-direction-arrow${highlighted ? ' route-direction-arrow-highlighted' : ''}" style="transform: rotate(${angle}deg)">➤</span>`,
          iconSize: [16, 16],
          iconAnchor: [8, 8],
        }),
        interactive: false,
        keyboard: false,
        zIndexOffset: 1000,
      })
      arrow.addTo(routeLayers)
    })
  })
}

function addRouteLayers(map, routes, selectedRouteId, markerRoutes, interactivePorts, routeLanes) {
  const routeLayers = L.layerGroup().addTo(map)
  const connectionLayers = L.layerGroup().addTo(routeLayers)
  const locations = new Map()
  const focusedRoute = routes.find((route) => route.route_id === selectedRouteId)
  const focusedLane = routeLanes.find((lane) =>
    lane.routes.some((route) => route.route_id === selectedRouteId),
  )
  const focusedOrigin = focusedRoute && getCoordinates(focusedRoute.origin)
  const focusedDestination = focusedRoute && getCoordinates(focusedRoute.destination)
  const focusedCenterLongitude = focusedOrigin && focusedDestination
    ? (focusedOrigin[1] + longitudeNear(focusedDestination[1], focusedOrigin[1])) / 2
    : null

  markerRoutes.forEach((route) => {
    const originCoordinates = getCoordinates(route.origin)
    const destinationCoordinates = getCoordinates(route.destination)
    if (originCoordinates) {
      locations.set(getEnglishLocationName(route.origin), originCoordinates)
    }
    if (destinationCoordinates) {
      locations.set(getEnglishLocationName(route.destination), destinationCoordinates)
    }
  })

  addRouteConnections(connectionLayers, routeLanes, selectedRouteId)

  locations.forEach((coordinates, location) => {
    const popup = document.createElement('span')
    const normalizedLocation = normalizeLocation(location)
    const connectedRoutes = markerRoutes.filter((route) =>
      normalizeLocation(getEnglishLocationName(route.origin)) === normalizedLocation ||
      normalizeLocation(getEnglishLocationName(route.destination)) === normalizedLocation,
    )
    const selectedEndpoint = connectedRoutes.find(
      (route) => route.route_id === selectedRouteId,
    )
    const endpointRole = selectedEndpoint
      ? normalizeLocation(getEnglishLocationName(selectedEndpoint.origin)) === normalizedLocation
        ? 'Origin'
        : 'Destination'
      : ''
    popup.textContent = interactivePorts
      ? `${location}: ${connectedRoutes.length} connected route options. Showing up to 12.`
      : `${endpointRole ? `${endpointRole}: ` : 'Port location: '}${location}`
    const isRouteEndpoint = connectedRoutes.some((route) => route.route_id === selectedRouteId)
    const markerCoordinates = focusedCenterLongitude == null
      ? coordinates
      : [coordinates[0], longitudeNear(coordinates[1], focusedCenterLongitude)]
    const marker = L.circleMarker(markerCoordinates, {
      radius: isRouteEndpoint ? 7 : 5,
      color: '#ffffff',
      weight: 2,
      fillColor: isRouteEndpoint ? '#d97732' : '#087f8c',
      fillOpacity: 1,
      className: isRouteEndpoint ? 'route-port-marker route-port-marker-selected' : 'route-port-marker',
    }).bindPopup(popup).bindTooltip(`${endpointRole ? `${endpointRole}: ` : ''}${location}`, {
      direction: 'top',
      offset: [0, -7],
      permanent: markerRoutes.length <= 1,
      className: 'route-port-label',
    })
      .addTo(routeLayers)

    if (interactivePorts) {
      marker.on('click', () => {
        connectionLayers.clearLayers()
        addRouteConnections(
          connectionLayers,
          buildRouteLanes(connectedRoutes.slice(0, 12)),
          selectedRouteId,
        )
      })
    }
  })

  if (focusedRoute && focusedOrigin && focusedDestination) {
    const focusPath = (focusedLane?.segments || []).flatMap((segment) => {
      let previousLongitude = focusedOrigin[1]
      return segment.map(([latitude, longitude]) => {
        const unwrappedLongitude = longitudeNear(longitude, previousLongitude)
        previousLongitude = unwrappedLongitude
        return [latitude, unwrappedLongitude]
      })
    })
    const focusBounds = focusPath.length
      ? focusPath
      : [
        focusedOrigin,
        [focusedDestination[0], longitudeNear(focusedDestination[1], focusedOrigin[1])],
      ]
    map.fitBounds(L.latLngBounds(focusBounds).pad(0.12), {
      paddingTopLeft: [28, 28],
      paddingBottomRight: [28, 42],
      maxZoom: selectedRouteId ? 7 : 4,
      minZoom: 1.5,
    })
  } else if (locations.size > 1) {
    map.fitBounds(L.latLngBounds([...locations.values()]).pad(0.12), {
      paddingTopLeft: [28, 28],
      paddingBottomRight: [28, 42],
      maxZoom: 4,
      minZoom: 1.5,
    })
  } else if (locations.size === 1) {
    map.setView([...locations.values()][0], 5)
  } else {
    map.setView([18, 15], 2)
  }

  return routeLayers
}

export default function RouteMap({
  routes,
  markerRoutes,
  interactivePorts = false,
  selectedRouteId = '',
  className = '',
}) {
  const containerRef = useRef(null)
  const mapRef = useRef(null)
  const routeLayersRef = useRef(null)
  const [tileError, setTileError] = useState(false)
  const routeList = useMemo(() => routes || [], [routes])
  const routeLanes = useMemo(() => buildRouteLanes(routeList), [routeList])
  const markerRouteList = useMemo(
    () => markerRoutes || routeList,
    [markerRoutes, routeList],
  )
  const routeWarnings = routeLanes
    .filter((lane) => lane.hasCoordinates && lane.error)
    .map((lane) => `${lane.origin} → ${lane.destination}`)

  useEffect(() => {
    if (!containerRef.current) return undefined

    const map = L.map(containerRef.current, {
      scrollWheelZoom: false,
      preferCanvas: true,
      zoomControl: true,
      worldCopyJump: true,
    })
    map.attributionControl.setPrefix(false)
    const tiles = L.tileLayer(
      'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
      {
        attribution: 'Tiles &copy; Esri &mdash; Source: Esri, TomTom, Garmin, FAO, NOAA, USGS, &copy; OpenStreetMap contributors, and the GIS User Community',
        maxZoom: 19,
        updateWhenIdle: true,
        keepBuffer: 3,
      },
    ).addTo(map)
    tiles.on('tileerror', () => setTileError(true))
    tiles.on('tileload', () => setTileError(false))
    mapRef.current = map
    const resizeObserver = new ResizeObserver(() => map.invalidateSize({ pan: false }))
    resizeObserver.observe(containerRef.current)

    return () => {
      resizeObserver.disconnect()
      tiles.off()
      map.remove()
      mapRef.current = null
    }
  }, [])

  useEffect(() => {
    if (!mapRef.current) return
    if (routeLayersRef.current) routeLayersRef.current.remove()
    routeLayersRef.current = addRouteLayers(
      mapRef.current,
      routeList,
      selectedRouteId,
      markerRouteList,
      interactivePorts,
      routeLanes,
    )
    requestAnimationFrame(() => mapRef.current?.invalidateSize({ pan: false }))
  }, [routeList, markerRouteList, interactivePorts, routeLanes, selectedRouteId])

  const unmappedLocations = useMemo(() => {
    const locations = new Set()
    markerRouteList.forEach((route) => {
      if (!getCoordinates(route.origin)) locations.add(route.origin)
      if (!getCoordinates(route.destination)) locations.add(route.destination)
    })
    return [...locations]
  }, [markerRouteList])

  return (
    <div className={`route-map osm-route-map ${className}`}>
      <div
        ref={containerRef}
        className="osm-route-map-canvas"
        role="img"
        aria-label="Map showing port locations and maritime corridors with origin-to-destination direction arrows"
      />
      {unmappedLocations.length > 0 && (
        <div className="route-map-notice" role="status">
          Map coordinates unavailable for: {unmappedLocations.join(', ')}
        </div>
      )}
      {routeWarnings.length > 0 && (
        <div className="route-map-notice" role="status">
          Sea corridor unavailable for: {routeWarnings.slice(0, 4).join(', ')}
          {routeWarnings.length > 4 ? `, and ${routeWarnings.length - 4} more` : ''}.
          No straight-line fallback is shown.
        </div>
      )}
      {tileError && (
        <div className="route-map-tile-error" role="status">
          Map tiles are unavailable. Route and port markers may still be visible.
        </div>
      )}
      <div className="route-map-footnote">
        <span><i className="route-map-legend-port" /> Port</span>
        <span><i className="route-map-legend-route" /> Indicative sea corridor · arrows show direction</span>
        <small>Not navigation data or live vessel tracking</small>
      </div>
    </div>
  )
}
