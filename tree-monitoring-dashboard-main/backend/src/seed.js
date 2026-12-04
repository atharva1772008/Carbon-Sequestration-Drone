require('dotenv').config({
  path: require('path').join(__dirname, '../.env'),
});

const mongoose = require('mongoose');
const TreeData = require('./models/TreeData');

const DAY_MS = 24 * 60 * 60 * 1000;

// Demo records — trees around the SAKEC Ground (Shah & Anchor Kutchhi
// Engineering College), Chembur, Mumbai. Coordinates follow the ground
// perimeter (offset slightly inward) so the pins sit on the real ground.
// `daysAgo` spreads the timestamps so the dashboard looks realistic.
const DEMO_RECORDS = [
  { treeId: 'TREE-DEMO-01', tofMeasurement: 142.5, latitude: 19.048341, longitude: 72.912300, altitude: 26.4, daysAgo: 6 },
  { treeId: 'TREE-DEMO-02', tofMeasurement: 87.2, latitude: 19.048305, longitude: 72.912508, altitude: 25.8, daysAgo: 5 },
  { treeId: 'TREE-DEMO-03', tofMeasurement: 210.0, latitude: 19.048172, longitude: 72.912565, altitude: 27.1, daysAgo: 5 },
  { treeId: 'TREE-DEMO-04', tofMeasurement: 65.8, latitude: 19.047986, longitude: 72.912517, altitude: 24.6, daysAgo: 4 },
  { treeId: 'TREE-DEMO-05', tofMeasurement: 178.3, latitude: 19.047776, longitude: 72.912494, altitude: 26.9, daysAgo: 4 },
  { treeId: 'TREE-DEMO-06', tofMeasurement: 95.6, latitude: 19.047824, longitude: 72.912285, altitude: 27.8, daysAgo: 3 },
  { treeId: 'TREE-DEMO-01', tofMeasurement: 139.9, latitude: 19.048341, longitude: 72.912300, altitude: 26.5, daysAgo: 3 },
  { treeId: 'TREE-DEMO-07', tofMeasurement: 320.4, latitude: 19.047866, longitude: 72.912088, altitude: 28.2, daysAgo: 2 },
  { treeId: 'TREE-DEMO-08', tofMeasurement: 54.1, latitude: 19.048066, longitude: 72.912151, altitude: 23.9, daysAgo: 2 },
  { treeId: 'TREE-DEMO-02', tofMeasurement: 90.0, latitude: 19.048305, longitude: 72.912508, altitude: 25.9, daysAgo: 1 },
  { treeId: 'TREE-DEMO-09', tofMeasurement: 245.7, latitude: null, longitude: null, altitude: null, daysAgo: 1 },
  { treeId: 'TREE-DEMO-10', tofMeasurement: 123.4, latitude: 19.048257, longitude: 72.912180, altitude: 26.2, daysAgo: 0 },
];

function buildDocuments() {
  const now = Date.now();

  return DEMO_RECORDS.map((record, index) => {
    const createdAt = new Date(
      now - record.daysAgo * DAY_MS - index * 37 * 60 * 1000
    );

    return {
      treeId: record.treeId,
      tofMeasurement: record.tofMeasurement,
      imageName: null,
      latitude: record.latitude,
      longitude: record.longitude,
      altitude: record.altitude,
      isSeed: true,
      createdAt,
      updatedAt: createdAt,
    };
  });
}

function printUsage() {
  console.log(`
Usage: node src/seed.js [--clear | --reset]

  (no flag)   Insert demo seed records (removes old seed records first)
  --clear     Remove only the demo seed records
  --reset     Remove ALL tree records (full database reset)
  --help      Show this help
`);
}

async function main() {
  const args = process.argv.slice(2);

  if (args.includes('--help') || args.includes('-h')) {
    printUsage();
    return;
  }

  const isReset = args.includes('--reset');
  const isClear = args.includes('--clear');

  if (!process.env.MONGO_URI) {
    console.error('❌ MONGO_URI is missing. Add it to backend/.env');
    process.exitCode = 1;
    return;
  }

  console.log('⏳ Connecting to MongoDB...');
  await mongoose.connect(process.env.MONGO_URI);
  console.log(
    `✅ Connected: ${mongoose.connection.host}/${mongoose.connection.name}`
  );

  try {
    if (isReset) {
      const { deletedCount } = await TreeData.deleteMany({});
      console.log(`🧨 Reset complete — removed ALL ${deletedCount} tree record(s).`);
      return;
    }

    if (isClear) {
      const { deletedCount } = await TreeData.deleteMany({ isSeed: true });
      console.log(`🧹 Removed ${deletedCount} demo seed record(s).`);
      return;
    }

    // Default mode: reseed. Clear previous seed data first so it is repeatable.
    const cleared = await TreeData.deleteMany({ isSeed: true });

    if (cleared.deletedCount > 0) {
      console.log(
        `♻️  Removed ${cleared.deletedCount} old seed record(s) before reseeding.`
      );
    }

    const docs = buildDocuments();
    const result = await TreeData.collection.insertMany(docs);
    console.log(`🌱 Inserted ${result.insertedCount} demo record(s).`);
  } finally {
    await mongoose.disconnect();
    console.log('🔌 Disconnected from MongoDB.');
  }
}

main().catch((error) => {
  console.error('❌ Seed script failed:', error.message);
  process.exit(1);
});
