using System.Buffers.Binary;

namespace LostArk.Archive.Core.Bnk;

internal static class LostArkWwiseAudioCodec
{
    private static readonly byte[] CommonEncryptedMagic = [0x3e, 0xce, 0xa6, 0x74];
    private static readonly byte[] AlternateEncryptedMagic = [0x83, 0x67, 0xa9, 0xd1];

    private static readonly AudioProfile[] Profiles =
    [
        new(
            Name: "Steam",
            KeyHex:
            "bc0c32ee72e31aebf9572902441584b180db88443382e12b70639210b981082d725422026ecb459e970693ad54ebe1950eec392f802d9d3929067d0e" +
            "510932774ffb8eeff28143b495e8ab2ced33d68381fb02cc48d8ab44b5e7d7674d364d8dd31b5d585cf1a28ba984989781714af42ef98c5506642f76" +
            "4f4a390aa8da665e9a1d57d2d57e268f587622c33f13c2449ce13853a9f7866eeae60812b797e1cd1e39fb6319771fafd2fcfb8f416b363c87f36dc5" +
            "a112b4a296e7e6ed7614d6c09354a505165e2a25c28880acfaf62d7fafca8ac32a1b2c0b8459cc318f3138bd253afaecc5312528c94703189007a69e" +
            "ba673eaa8812967727997fbc91f8949050c186c0fa3fb97ea562f9e118137a7db12d7628f28c3413a382c42bb06795d0b271c7cd7fe5a37bacbe0526" +
            "18b45f141f020b64816c9dc28d731c77798dcc3dcb292fa54babfcca89fa7a33860df9ee23b00cae5b314e45d204400cc92b011ff1c65aee84b9c872" +
            "053fda86f16a3c7f792c54c8811de199d9e8d1476bef015df85b40bfb20a6968e798a91c56c65368c7c0929cd5389cd3e4bf149be68007143d7c8c95" +
            "2a7ccb6ec2eadfe773c4431394697faa5d6487c0bd6bd9f2f4cd81669194ddd939bc3e4bf323d9e957b35f1f7c01067d015cb5d8f4cbd7bda1d879f3" +
            "697956dee669d8d62b34b53a899c68090bb975f2c6046434dd04e36ce47fa81ba9e480dd5d803812282f51cca57b4e5763cdb1e662852d65142100e1" +
            "846bf0aa8a9a90a41b89ab8a8163ca97b1978e62b48b0917cdc0b723b61bc93b7f558dbb3da5420beaa93cd9222665feba95b27c929d2cf762d9dcc8" +
            "e26ced00be6f0a2bd50e590b5482770b4f2ff3a65ab76820684da8e129945962c878287dbb3b1ab21c3a29ab3ba6270f2521a732e4366e2a04cc9771" +
            "c5280240b3f642db5af94f1314418a208ebbe4c02698bb07eb267c910afd78eea3a8ebf238e8f644634ab42bd0941da3aa4e9a47e6d54a2d6bf9538d" +
            "79afd15b80606f6b5596e6a5c4a05cdbe290365709d8e5bb623107cd5dbe873e9469c9b27758aa6f25b14e1466f38246786e49dac2fa84a0c816f84e" +
            "59a00e960ea8105ad5a96389e4c5325689d1546daec054ee74ac7a98e428e8615f5b1683a2b705bde2276fce0bbef4fbc72d16f6c18a9f984c1f2161" +
            "2d7774adbf012a89aeaeb3d1cb96"),
        new(
            Name: "RU",
            KeyHex:
            "e1e39e8f466aa1b131708c47b42388d6ae889bf456793230db4df3c7914bcd738cf0a20e1e4596d67dd11ed96b6711159c5102fc3e9adfaac7433e73" +
            "e41bf870a94b39961dc95e48d6dd2aedbb8b6df3caffebc783da11faae486e6154947a4807e7457fbb550dbfcb79f8eb7d39ea7474e4906fa3455c22" +
            "16d298a51bef5567387642833ede8d214da6250dcdcc27ce70f38d380da10249029154cf24fd47904f98dbc47895a649d811e0fc902ec24fc3b0d68f" +
            "6de259402f2ed321929ac4c4726d515e08756c75d00c2c25a222a609227ade502558d4e64ee2b05061d7d7b215143b1ef63c544773305f6b0e199df5" +
            "9edc9e2c7facb028ad8f2f4a146a9177714916eba29cb4cf91edf92803117bd69fb80e4f5e975d324743bf96e387264f6484c894461da865d9418d55" +
            "0e0719758f6f104356d8a81f8547ed189abdf9543059951a816f0ec376daa0e364f9ba926306facb41447507ce5aa1eb3a1fead9cfe1d2b6a786b214" +
            "ac2346678dca27a725ded4d5e5d647b0b0bb22d340a9a31ada5925d1cc4acac3a31e125a8af641a1f99db59efb94ce667cf7ab2f9addd829f9cdabb0" +
            "4c6ac9fbad2c1cb930a5f069aea6c6690fa95949c2a86c88391a9d78316493cb71341ba73dfd7f2ab184a894e586d00baef6bc8e691f0678fa5cf7ac" +
            "96ca651c10d82ec0e7f260b3650c921dd8c86248efb128bfcc49f97d82d50930c2bfd95f7fc20fa1a70d55436489b612658c5de30d94a61b9194be2e" +
            "0eb2750cbffa27e0f542acd25caa0a4332508d655c8bb0587bb18b11bc92abba4e043425953f66fed2c72574555d4d22c1b50868ed2ec43dbde5c121" +
            "7996884a272122166952b9132aba5f53cee2124bb57d2fd610b610c78b2b53659e62d9b5a4783893202254afd5fdb8dcffc2c6d1fc4a0ea40eba7a09" +
            "2c6fd61330fd963a4e9457842d09e37c1774a9ef467b7c37ce57c060a3aa55fce412d857bbb6805890a9e2a6465690257cd46781484d4aac11a4e099" +
            "2d8c59e1b0f5a8b3c8f48fbcc9f06c65a46bc529e6d3eea7936cc5b79b856c1c513ed0ff3c8ce67a5d95372e50a6fe46490285db45ea40331d3eae52" +
            "5a31545723571b466d7e56d39b2329d388e328c30c5c7e24a9d886fb66ec5bdf38f9aac8584e25e5b642e243ae2f101047633899394be464d3238508" +
            "42d3d976cbe5adddb7723b3921dd"),
        new(
            Name: "JP",
            KeyHex:
            "028ad5afb6836118997b1c34b56787415331cf9f15198392dcbc0528d1ff9c9c2a703aafd85a46c032584b56e0d718ff3f2c1c7749a123d206d91b6d" +
            "f816eeae65ed6be2f473cce5d42f902d378ee420a1c7d411aca64930ce2736a2f292b9b860d7ee90dbd63fb91cbedab8bff6ee10da06aa3474c62580" +
            "339193419bceef147528f2772f17dad51778b56d10f52098c92afbe6362a145a11b49296ebd9800525345b4ccb55ef8fb8b89d1c3ce1942f57d40c9e" +
            "4094c3b2800d5c885e8ce0e48161ac35bbeb5345914356e937f2357fd60b63ddc8c4864934835f7fcdc4820f7a8fc167a22fe744508286323105ddf9" +
            "91d4148a215058cdc3159c0aa2190dc5b62dc08dca9cdaae825b180f624503cdae243d0226dbc2032264dd90dbff335e8d609768ae3a92f7ee14f22e" +
            "35a2780852664768092d1d7d5eee48e119e8f568cdcc0893058d1ec21ff59a937773e481a3d167375a89a37998c19eb68a3851247a993ffc452ea3d1" +
            "f4b26e89ab556164c68eba334625baf338b949d7d63a8e96c59d8f1488934b6311c7202372ca3355e44923ab66a454cdda55a088cd12f9a0e29eb047" +
            "78e5f062470795ff3140c583af05c6c22d1d753393f9c775e692d3f23bdd693432f91e6c2b433e5e7f0b6ebae4b4d9fb50f5e49e58952ff7747be790" +
            "4cde28b5b655ef82867ab4fce40e0bf505597d77399146ba2e5c5326dc95ccd33cbc91754474ce1e1a4c94fd1ce884c625b91d2dbaab957bd5fe5f77" +
            "cadc98f8dc70df67fe54fc1ae28a4437197c8e382c4d5e623b975a7f12d6c06926151e992d1914cfcba0eac1f621e015ec3be3f6591c84ba5b12e5ab" +
            "74df92c8e5b681d13a5b8e76e4105972ac7c5c294b77b076f8211a098370e18a844e0a07ee3dbeb855b751094efb2285aa8b7308d0e31dcc7e7c4bbe" +
            "b9bc55562080e5b7bc2c6edd4ce35e6892b3b7ac0cb5849ccb6312c6141fc502bdf33d20b44fd3f04d979f3ab14a7ff04e8f8d992a4de09aa1963c4e" +
            "1b10b573f5d76a4e330819b6daff047ddfdef0701fe0288f6c948d2eb4682b79bfb7b801a1c25c3b9074b39f16ccc44252436d8b31a47740586245d5" +
            "ac22555f722811407a3a532197b63ee5ddf2474109294985b05534a4e36248067e2a0da7296b303d911c69fbde71848fb66aab44942596cdb75ed24f" +
            "6a73886f45d4229be9b32b75b027"),
        new(
            Name: "TW",
            KeyHex:
            "96227628af36435fe2272373c081263e21b93f5f6cb32f393554ea16220a3e7d51e2b482ded568a0f6327d1437cbe1e62aa5b29fa66785500cab8a4f" +
            "c5136aa9e1b773912a4d5bd290700fc05b2806672e9ad7311d58204c19a8728b2396275d40907814c764fe2b20801f5730582ff3dd260c92ac45d82b" +
            "5f598baea3c4be5edf85f4ff72e8f19d3f9c12a4383445a5cde9be6fe19d8e6c517725e7af8ecc053903d3e3c9e8e71fd1c78133ea78f506378f9727" +
            "df0f0f9f4884e88286107916c6690ecc62cd73342f9b636959e5dc8182c58b67df2ccc3137cca72ac880a988b5d4eab61f1324ba303bd217d99b8840" +
            "907c467aba3ecae03bcc33f3cd8efca7e91a59bb846ec5458ff8015d3f24edd9c0855732359ad19312896e37fbfd54d2cac4cddc49ab46bcca6ca7f9" +
            "adc09656bf6541d0df1df3d2fffb07b1a9f860eaeaee21331d827bc6a11568b8b09b66371765396de529c51a517bf5a7da9c68a4f3df36e8a90d4f5b" +
            "74eacbf2d83d7534b81973aa34e80e0e324bde54233f873cdf148bd353f4d0dea3215dca706a906a7e16461d2ec120bd4f349d84c73ac8fe8ccad639" +
            "947136fa4ab398a2874876ee2fa3416fe49527fa9773dc5801891d31045f119fd60a622d9524799c4207117fbbfba0591ba1aaf73495a30351b317e2" +
            "0d46b1358ec7ac5eeab0347fa4074b25af9a4a4d33a31b6189acb87b7013565f6133cf1cc54e7713ea0ddf2754811fbd709616bd829c7274e48398a2" +
            "fcabd40e52316b5ff89804dcfdefc29eb9f56c27221625dbce08075a5ad32480d53dd699dbabc13622a61b2d33cdbd369ecc0559d198dc9e761a536a" +
            "59f5446bb85d34e8b35d87b2d05331a5c75f92316b954e29058a2c8d4545d1903d8b54ad9b8d3ddaac528c563070e9e21679756f936f3a3763565828" +
            "f23e2764ec747c9287335b5e64b9675e8376a543fbf6bfb7f4a4600e70335c513a4773ca0bfe5780b52440620c6d6ff110e791112f5aa291fc02ffe5" +
            "81cd75e5ac11231e0c9ee6896db943bafb489b3a20c56e830b7a8e82baa6aaed07e1dc0f3cc6d429f89057827f50e1be38a03cdc6788bc62e026f2b2" +
            "4b2d7a4e35063f82765e3baa6f5a92fd6ac7bab769e6b336af28d80c643a3585b3181e5ba5d27e6635a1b1a3994c1beed6ba6216ef089e3e597ac930" +
            "780c2095800a073b8e3d6cf09c88"),
        new(
            Name: "CN",
            KeyHex:
            "ede6d2293a8259ca151b6b48e27094c14247ba711a6b348326e97f8a123e212ddccb2ac816ab4bdf653257766da131e969b34794f1bf4339f80f5e51" +
            "4e7bd952e432a9f8d01c83fe7d2f96ae9ffe402318863f8016a1adccb95aea9d3f9341a0aaf4c950d13176287208fa94aeacca48870aabec50c47d0f" +
            "fd153f58d2b7e2103127f62b8b55e41bc748382012038b2580c9bcf438f62a73676d1fedc82564c6194014080b3736938d1fc9d5ef9a59b988118417" +
            "c1bccf8b3774ca9caa39f276c4957b108810ae7d841831b13908c82a23a003f764dd96b87455534662cce63414dd60665517dad7f6409f440cdc269c" +
            "1193617a764aa43e8e639742021c4ddd682fd5f11e33854a1c8de185d26527d9efe683b307ddf6bb99966392ecd2822a30e82c50f358eeee7c584ced" +
            "18f00d4d423701a44abcd8a6a27d3d1880118e92a855840d9be7dfa430db8cd446c57ca03e8b1cec5b0ae60ea655db8d3c3d42d10fe3af5eec736b17" +
            "de0f92cf9541c52a7127deccc7632b0a5ceb0a8f3f372868520b53402362cd8b02872845eb614ed31961e39dc17c2cbeb4b3fe7bb5aa3a8693deee42" +
            "e2e583d7ea3d0b8250e998762aad1486552f10c7678723d2d9699bb56a4e5316188ccc9cf3c7ed7a81c49bce723dfa68cefe04fde4723ac6a7f35490" +
            "3b464f46b5bde3f0edb7066124c5bbe1b7f6ba06f1ae145951046b0c470a02914d704d7ecb0a6e2c481bef3b4c7132d9197310370d9db23ce4de5e34" +
            "600f8c37d83cd5db6ee23e4c697f15e41ea53d5a63822eec9b78962912805fe582cedde25f0474e8f37d226f79d73ed5c2f71f72b29f7ee965c58a59" +
            "0d1bd3d072f87d790d15cde31cba8d0f2dc50a216f4bf92d880c69e49b267b62c8c66de62f1b198d2bfbcff0c0ad17ba66d846c7f76c88fff67e4273" +
            "6e4569dd43a9229ba209c166018bbddc5494ee2928444d8dd8ece1777eb705dc07bec18cd43f7aa81bccd19b34b5563c42250a2d775613b5e5f8a542" +
            "302f1dbfb6eb561cf463397dfa90b07c224c9611896982e87fdb23afb2c803ee7e1e2c7501789011416bb3a83f814f0552c11b44d736fcaded7463eb" +
            "23c79d80cd91cf2c687fa8e5fb596d453ae22ce06ddd73b0266541a24a883d040a373206ac880dcb89b6fc75f3fa3b1ad23b7119a907a330688b4426" +
            "41480f6ba69704e77d4ec82288b9")
    ];

    public static bool TryDecryptBnk(
        byte[] source,
        out byte[] decrypted,
        out string profileName,
        out bool wasEncrypted,
        out string error)
    {
        decrypted = [];
        profileName = string.Empty;
        error = string.Empty;
        wasEncrypted = false;

        if (source.Length < 8)
        {
            error = "File is too small to contain a BNK header.";
            return false;
        }

        if (source.AsSpan().StartsWith("BKHD"u8))
        {
            decrypted = source.ToArray();
            profileName = "Plain";
            return true;
        }

        if (!HasKnownEncryptedMagic(source))
        {
            error = "File is not a plain BNK and does not use a known Lost Ark audio magic.";
            return false;
        }

        foreach (var profile in Profiles)
        {
            var candidate = source.AsSpan(4).ToArray();
            TransformInPlace(candidate, profile.Key);
            if (!LooksLikeBnk(candidate))
            {
                continue;
            }

            decrypted = candidate;
            profileName = profile.Name;
            wasEncrypted = true;
            return true;
        }

        error = "Failed to decrypt BNK with the known Lost Ark audio key profiles.";
        return false;
    }

    private static bool HasKnownEncryptedMagic(ReadOnlySpan<byte> source)
    {
        return source.StartsWith(CommonEncryptedMagic) || source.StartsWith(AlternateEncryptedMagic);
    }

    private static void TransformInPlace(byte[] buffer, byte[] key)
    {
        const int period = 0x356;
        if (key.Length != period)
        {
            throw new InvalidOperationException($"Expected Lost Ark audio key length {period}, got {key.Length}.");
        }

        for (var index = 0; index < buffer.Length; index++)
        {
            var block = index / period;
            var mask = (byte)(key[index % period] ^ (block % 0xff));
            buffer[index] ^= mask;
        }
    }

    private static bool LooksLikeBnk(ReadOnlySpan<byte> data)
    {
        if (data.Length < 8 || !data.StartsWith("BKHD"u8))
        {
            return false;
        }

        var offset = 0;
        while (offset < data.Length)
        {
            var remaining = data.Length - offset;
            if (remaining < 8)
            {
                for (var i = offset; i < data.Length; i++)
                {
                    if (data[i] != 0)
                    {
                        return false;
                    }
                }

                return true;
            }

            var sectionSize = checked((int)BinaryPrimitives.ReadUInt32LittleEndian(data.Slice(offset + 4, 4)));
            var endOffset = offset + 8 + sectionSize;
            if (sectionSize < 0 || endOffset > data.Length)
            {
                return false;
            }

            offset = endOffset;
        }

        return true;
    }

    private sealed record AudioProfile(string Name, byte[] Key)
    {
        public AudioProfile(string Name, string KeyHex)
            : this(Name, Convert.FromHexString(KeyHex))
        {
        }
    }
}
