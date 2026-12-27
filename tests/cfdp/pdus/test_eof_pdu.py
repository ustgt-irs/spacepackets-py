from unittest import TestCase

from spacepackets.cfdp import (
    NULL_CHECKSUM_U32,
    ConditionCode,
    CrcFlag,
    Direction,
    LargeFileFlag,
    TransmissionMode,
)
from spacepackets.cfdp.conf import PduConfig
from spacepackets.cfdp.pdu import AckPdu, DirectiveType, EofPdu, PduFactory, TransactionStatus
from spacepackets.cfdp.tlv import EntityIdTlv
from spacepackets.util import ByteFieldU16, ByteFieldU32


class TestEofPdu(TestCase):
    def setUp(self) -> None:
        self.pdu_conf = PduConfig.default()
        self.eof_pdu = EofPdu(file_checksum=NULL_CHECKSUM_U32, file_size=0, pdu_conf=self.pdu_conf)

    def test_eof_pdu(self):
        self.assertEqual(self.eof_pdu.pdu_file_directive.header_len, 8)
        self.assertEqual(self.eof_pdu.direction, Direction.TOWARDS_RECEIVER)
        expected_packet_len = 8 + 1 + 4 + 4
        self.assertEqual(self.eof_pdu.packet_len, expected_packet_len)
        eof_pdu_raw = self.eof_pdu.pack()
        expected_header = bytearray([0x20, 0x00, 0x0A, 0x00, 0x00, 0x00, 0x00, 0x04])
        expected_header.append(0)
        expected_header.extend(NULL_CHECKSUM_U32)
        # File size is 0 as 4 bytes
        expected_header.extend(bytes([0x00, 0x00, 0x00, 0x00]))
        self.assertEqual(eof_pdu_raw, expected_header)
        eof_unpacked = EofPdu.unpack(data=eof_pdu_raw)
        self.assertEqual(eof_unpacked.pack(), eof_pdu_raw)
        eof_pdu_raw = eof_pdu_raw[:-2]
        with self.assertRaises(ValueError):
            EofPdu.unpack(data=eof_pdu_raw)

        fault_loc_tlv = EntityIdTlv(entity_id=bytes([0x00, 0x01]))
        self.assertEqual(fault_loc_tlv.packet_len, 4)
        self.eof_pdu.fault_location = fault_loc_tlv
        self.assertEqual(self.eof_pdu.packet_len, expected_packet_len + 4)
        eof_pdu_with_fault_loc = self.eof_pdu
        eof_pdu_with_fault_loc_raw = eof_pdu_with_fault_loc.pack()
        self.assertEqual(len(eof_pdu_with_fault_loc_raw), expected_packet_len + 4)
        eof_pdu_with_fault_loc_unpacked = EofPdu.unpack(data=eof_pdu_with_fault_loc_raw)
        self.assertEqual(
            eof_pdu_with_fault_loc_unpacked.fault_location.pack(), fault_loc_tlv.pack()
        )

        with self.assertRaises(ValueError):
            EofPdu(file_checksum=bytes([0x00]), file_size=0, pdu_conf=self.pdu_conf)

    def test_large_file_flag(self):
        expected_packet_len = 8 + 1 + 4 + 8
        self.pdu_conf.file_flag = LargeFileFlag.LARGE
        eof_pdu_large_file = EofPdu(
            file_checksum=NULL_CHECKSUM_U32, file_size=0, pdu_conf=self.pdu_conf
        )
        self.assertEqual(eof_pdu_large_file.direction, Direction.TOWARDS_RECEIVER)
        self.assertEqual(eof_pdu_large_file.packet_len, expected_packet_len)
        eof_pdu_large_file_raw = eof_pdu_large_file.pack()
        self.assertEqual(len(eof_pdu_large_file_raw), expected_packet_len)

    def test_with_crc(self):
        self.pdu_conf.crc_flag = CrcFlag.WITH_CRC
        eof = EofPdu(file_checksum=0, file_size=0, pdu_conf=self.pdu_conf)
        expected_packet_len = eof.header_len + 1 + 4 + 4 + 2
        self.assertEqual(eof.packet_len, expected_packet_len)
        eof_raw = eof.pack()
        self.assertEqual(len(eof_raw), expected_packet_len)
        # verify we can round-trip pack/unpack
        eof_unpacked = EofPdu.unpack(data=eof_raw)
        self.assertEqual(eof_unpacked, eof)
        self.assertEqual(eof_unpacked.pack(), eof.pack())

    def test_from_factory(self):
        eof_pdu_raw = self.eof_pdu.pack()
        pdu_holder = PduFactory.from_raw_to_holder(eof_pdu_raw)
        self.assertIsNotNone(pdu_holder.pdu)
        eof_pdu = pdu_holder.to_eof_pdu()
        self.assertIsNotNone(eof_pdu)
        self.assertEqual(eof_pdu, self.eof_pdu)

    def test_non_zero_condition_code_roundtrip(self):
        pdu_conf = PduConfig(
            source_entity_id=ByteFieldU16(11),
            dest_entity_id=ByteFieldU16(21),
            transaction_seq_num=ByteFieldU32(1),
            trans_mode=TransmissionMode.ACKNOWLEDGED,
            direction=Direction.TOWARDS_RECEIVER,
            crc_flag=CrcFlag.NO_CRC,
            file_flag=LargeFileFlag.NORMAL,
        )
        eof_pdu = EofPdu(
            pdu_conf=pdu_conf,
            file_checksum=bytes(4),
            file_size=96,
            condition_code=ConditionCode.CANCEL_REQUEST_RECEIVED,
            fault_location=EntityIdTlv(ByteFieldU16(11).as_bytes),
        )
        raw = eof_pdu.pack()
        self.assertEqual(raw[eof_pdu.pdu_file_directive.header_len], 0xF0)

        unpacked = EofPdu.unpack(raw)
        self.assertIs(unpacked.condition_code, ConditionCode.CANCEL_REQUEST_RECEIVED)
        self.assertEqual(unpacked, eof_pdu)
        self.assertEqual(unpacked.pack(), raw)

        # Verify an EOF (cancel) frame from another implementation (Yamcs 5.14.2)
        yamcs_eof = bytes.fromhex("20000e13000b00000459001504f07e96aeb8000000600602000b")
        decoded = PduFactory.from_raw_to_holder(yamcs_eof).to_eof_pdu()
        self.assertIs(decoded.condition_code, ConditionCode.CANCEL_REQUEST_RECEIVED)

        # Verify an ACK (EOF) using the decoded condition code packs cleanly
        ack = AckPdu(
            pdu_conf=pdu_conf,
            directive_code_of_acked_pdu=DirectiveType.EOF_PDU,
            condition_code_of_acked_pdu=decoded.condition_code,
            transaction_status=TransactionStatus.ACTIVE,
        )
        ack_raw = ack.pack()
        self.assertEqual(ack_raw[ack.pdu_file_directive.header_len + 1], 0xF1)
