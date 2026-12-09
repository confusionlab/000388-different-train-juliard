// Alembic groom writer for Unreal's groom importer (Blender's exporter cannot write the groom_* attributes).
// Built against the Alembic 1.8.9 / Imath 3.2.2 libraries that ship with Unreal 5.8 (see hair_abc_build.ps1).
//
//   hair_abc_write <strands.bin> <out.abc> <m|ue>
// strands.bin (little endian): int32 nCurves, int32 nPoints, int32 counts[nCurves], float32 P[nPoints*3] (Blender world, metres),
//   float32 width_cm[nPoints], int32 group[nCurves], int32 guide[nCurves]
// m : positions as they are (metres, Z up, character faces -Y); the curve schema's widths in metres
// ue: positions (x, -y, z) * 100 (Unreal centimetres); the curve schema's widths in centimetres
// Both carry groom_width (per vertex, cm), groom_group_id (per curve), groom_guide (per curve), groom_id (per curve).
#include <Alembic/Abc/All.h>
#include <Alembic/AbcCoreOgawa/All.h>
#include <Alembic/AbcGeom/All.h>
#include <cstdio>
#include <string>
#include <vector>

using namespace Alembic::Abc;
using namespace Alembic::AbcGeom;

int main(int argc, char** argv)
{
    if (argc < 4) { fprintf(stderr, "usage: hair_abc_write in.bin out.abc m|ue\n"); return 2; }
    FILE* f = fopen(argv[1], "rb");
    if (!f) { fprintf(stderr, "cannot open %s\n", argv[1]); return 1; }
    int32_t nc = 0, np = 0;
    fread(&nc, 4, 1, f); fread(&np, 4, 1, f);
    std::vector<int32_t> counts(nc), group(nc), guide(nc), ids(nc);
    std::vector<float> P(size_t(np) * 3), width(np), widthScene(np);
    bool ok = fread(counts.data(), 4, nc, f) == size_t(nc) && fread(P.data(), 4, size_t(np) * 3, f) == size_t(np) * 3 &&
              fread(width.data(), 4, np, f) == size_t(np) && fread(group.data(), 4, nc, f) == size_t(nc) && fread(guide.data(), 4, nc, f) == size_t(nc);
    fclose(f);
    if (!ok) { fprintf(stderr, "short read\n"); return 1; }
    bool ue = std::string(argv[3]) == "ue";
    std::vector<V3f> pts(np);
    for (int i = 0; i < np; ++i) {
        float x = P[3 * i], y = P[3 * i + 1], z = P[3 * i + 2];
        pts[i] = ue ? V3f(x * 100.f, -y * 100.f, z * 100.f) : V3f(x, y, z);
        widthScene[i] = ue ? width[i] : width[i] * 0.01f;
    }
    for (int i = 0; i < nc; ++i) ids[i] = i;
    {
        OArchive archive(Alembic::AbcCoreOgawa::WriteArchive(), argv[2]);
        OObject top(archive, kTop);
        OXform xf(top, "cellist_hair");
        XformSample xs; xf.getSchema().set(xs);
        OCurves curves(xf, "cellist_hairShape");
        OCurvesSchema& schema = curves.getSchema();
        OFloatGeomParam::Sample wSample(FloatArraySample(widthScene.data(), np), kVertexScope);
        OCurvesSchema::Sample sample(P3fArraySample(pts.data(), np), Int32ArraySample(counts.data(), nc), kLinear, kNonPeriodic, wSample);
        schema.set(sample);
        OCompoundProperty arb = schema.getArbGeomParams();
        OFloatGeomParam gw(arb, "groom_width", false, kVertexScope, 1);
        gw.set(OFloatGeomParam::Sample(FloatArraySample(width.data(), np), kVertexScope));
        OInt32GeomParam gg(arb, "groom_group_id", false, kUniformScope, 1);
        gg.set(OInt32GeomParam::Sample(Int32ArraySample(group.data(), nc), kUniformScope));
        OInt32GeomParam gd(arb, "groom_guide", false, kUniformScope, 1);
        gd.set(OInt32GeomParam::Sample(Int32ArraySample(guide.data(), nc), kUniformScope));
        OInt32GeomParam gi(arb, "groom_id", false, kUniformScope, 1);
        gi.set(OInt32GeomParam::Sample(Int32ArraySample(ids.data(), nc), kUniformScope));
    }
    // read back
    IArchive in(Alembic::AbcCoreOgawa::ReadArchive(), argv[2]);
    IObject xo = in.getTop().getChild(0);
    ICurves ic(xo.getChild(0), kWrapExisting);
    ICurvesSchema::Sample s; ic.getSchema().get(s);
    ICompoundProperty arb = ic.getSchema().getArbGeomParams();
    printf("wrote %s: %d curves, %d points (read back %d curves, %d points), arbGeomParams:", argv[2], nc, np,
           (int)s.getNumCurves(), (int)s.getPositions()->size());
    for (size_t i = 0; i < arb.getNumProperties(); ++i) printf(" %s", arb.getPropertyHeader(i).getName().c_str());
    printf("\n");
    return 0;
}
