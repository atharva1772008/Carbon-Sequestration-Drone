const mongoose = require('mongoose');

const TreeDataSchema = new mongoose.Schema(
  {
    // Unique identifier for the tree (assigned by the Pi operator)
    treeId: {
      type: String,
      required: [true, 'treeId is required'],
      trim: true,
    },

    // Distance reading from the Time-of-Flight sensor (in centimetres)
    tofMeasurement: {
      type: Number,
      required: [true, 'tofMeasurement is required'],
    },

    // Only the filename is stored — the full file lives in /uploads/
    imageName: {
      type: String,
      default: null,
    },

    // GPS latitude in decimal degrees (captured by the Pixhawk)
    latitude: {
      type: Number,
      min: -90,
      max: 90,
      default: null,
    },

    // GPS longitude in decimal degrees (captured by the Pixhawk)
    longitude: {
      type: Number,
      min: -180,
      max: 180,
      default: null,
    },

    // Altitude above mean sea level in metres
    altitude: {
      type: Number,
      default: null,
    },

    // Marks demo/seed records so they can be removed without touching real data.
    // Hidden from normal queries (select: false) and never returned by the API.
    isSeed: {
      type: Boolean,
      default: false,
      select: false,
    },
  },
  {
    // Automatically adds createdAt and updatedAt fields
    timestamps: true,
  }
);

module.exports = mongoose.model('TreeData', TreeDataSchema);
