const TreeData = require('../models/TreeData');

/**
 * Parse an optional numeric form field.
 * Returns null when the field is missing/empty, NaN when it is not a number.
 */
const parseOptionalNumber = (value) => {
  if (value === undefined || value === null || value === '') return null;
  const num = parseFloat(value);
  return Number.isFinite(num) ? num : NaN;
};

const isBlank = (value) => value === undefined || value === null || value === '';

/**
 * POST /api/tree/data
 * Called by the Raspberry Pi to submit a new reading.
 * Requires X-Secret-Key header and multipart/form-data body.
 *
 * Body fields:
 *   treeId         (string)  — Tree identifier
 *   tofMeasurement (number)  — TOF sensor reading in cm
 *   image          (file)    — Photo of the tree (optional but recommended)
 *   latitude       (number)  — GPS latitude in decimal degrees (optional)
 *   longitude      (number)  — GPS longitude in decimal degrees (optional)
 *   altitude       (number)  — GPS altitude above MSL in metres (optional)
 */
const addTreeData = async (req, res) => {
  try {
    const { treeId, tofMeasurement, latitude, longitude, altitude } = req.body;

    // Validate required fields
    if (!treeId || tofMeasurement === undefined) {
      return res.status(400).json({
        success: false,
        message: 'treeId and tofMeasurement are required fields',
      });
    }

    // ─── Location validation (optional, but must be consistent) ─────────────
    const hasLatitude = !isBlank(latitude);
    const hasLongitude = !isBlank(longitude);

    if (hasLatitude !== hasLongitude) {
      return res.status(400).json({
        success: false,
        message: 'latitude and longitude must be provided together',
      });
    }

    const parsedLatitude = parseOptionalNumber(latitude);
    const parsedLongitude = parseOptionalNumber(longitude);
    const parsedAltitude = parseOptionalNumber(altitude);

    if (hasLatitude && (Number.isNaN(parsedLatitude) || Number.isNaN(parsedLongitude))) {
      return res.status(400).json({
        success: false,
        message: 'latitude and longitude must be valid numbers',
      });
    }

    if (Number.isNaN(parsedAltitude)) {
      return res.status(400).json({
        success: false,
        message: 'altitude must be a valid number',
      });
    }

    if (hasLatitude && (parsedLatitude < -90 || parsedLatitude > 90)) {
      return res.status(400).json({
        success: false,
        message: 'latitude must be between -90 and 90',
      });
    }

    if (hasLongitude && (parsedLongitude < -180 || parsedLongitude > 180)) {
      return res.status(400).json({
        success: false,
        message: 'longitude must be between -180 and 180',
      });
    }

    // If a file was uploaded, multer puts it in req.file
    const imageName = req.file ? req.file.filename : null;

    const newRecord = await TreeData.create({
      treeId,
      tofMeasurement: parseFloat(tofMeasurement),
      imageName,
      latitude: hasLatitude ? parsedLatitude : null,
      longitude: hasLongitude ? parsedLongitude : null,
      altitude: parsedAltitude,
    });

    return res.status(201).json({
      success: true,
      message: 'Data saved successfully',
      data: newRecord,
    });
  } catch (error) {
    console.error('Error saving tree data:', error.message);
    return res.status(500).json({
      success: false,
      message: 'Server error while saving data',
    });
  }
};

/**
 * GET /api/tree/data
 * Returns all tree records sorted by newest first.
 * Each record includes a full imageUrl for the frontend to display.
 */
const getAllTreeData = async (req, res) => {
  try {
    const records = await TreeData.find().sort({ createdAt: -1 });

    // Build a full URL for the image so the frontend can render it directly
    const baseUrl = `${req.protocol}://${req.get('host')}`;

    const dataWithImageUrls = records.map((record) => ({
      _id: record._id,
      treeId: record.treeId,
      tofMeasurement: record.tofMeasurement,
      imageName: record.imageName,
      imageUrl: record.imageName
        ? `${baseUrl}/uploads/${record.imageName}`
        : null,
      latitude: record.latitude,
      longitude: record.longitude,
      altitude: record.altitude,
      createdAt: record.createdAt,
    }));

    return res.status(200).json({
      success: true,
      count: dataWithImageUrls.length,
      data: dataWithImageUrls,
    });
  } catch (error) {
    console.error('Error fetching tree data:', error.message);
    return res.status(500).json({
      success: false,
      message: 'Server error while fetching data',
    });
  }
};

module.exports = { addTreeData, getAllTreeData };
