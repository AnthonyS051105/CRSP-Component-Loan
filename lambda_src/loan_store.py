from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError


class Conflict(Exception):
    pass


class NotFound(Exception):
    pass


def encode(values):
    serializer = TypeSerializer()
    return {key: serializer.serialize(value) for key, value in values.items()}


def decode(values):
    deserializer = TypeDeserializer()
    return {key: deserializer.deserialize(value) for key, value in values.items()}


class LoanStore:
    def __init__(self, client, table):
        self.client = client
        self.table = table

    def has_active_loan(self, code):
        response = self.client.get_item(
            TableName=self.table,
            Key=encode({"pk": f"AKTIF#{code}"}),
            ProjectionExpression="pk",
            ConsistentRead=True,
        )
        return "Item" in response

    def get(self, loan_id):
        response = self.client.get_item(
            TableName=self.table,
            Key=encode({"pk": f"PINJAM#{loan_id}"}),
            ConsistentRead=True,
        )
        if "Item" not in response:
            raise NotFound("ID peminjaman tidak ditemukan.")
        return decode(response["Item"])

    def list(self, kode=None):
        params = {
            "TableName": self.table,
            "ConsistentRead": True,
            "FilterExpression": "begins_with(pk, :prefix)",
            "ExpressionAttributeValues": encode({":prefix": "PINJAM#"}),
        }
        if kode is not None:
            params["FilterExpression"] += " AND kodeKomponen = :kode"
            params["ExpressionAttributeValues"].update(encode({":kode": kode}))
        while True:
            page = self.client.scan(**params)
            for item in page["Items"]:
                yield decode(item)
            if "LastEvaluatedKey" not in page:
                return
            params["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def create(self, loan):
        anchor = {
            "pk": f"AKTIF#{loan['kodeKomponen']}",
            "idPeminjaman": loan["id"],
        }
        actions = [
            {"Put": {
                "TableName": self.table,
                "Item": encode(item),
                "ConditionExpression": "attribute_not_exists(pk)",
            }}
            for item in (loan, anchor)
        ]
        self._transaction(actions, "Komponen masih dipinjam atau transaksi berubah. Silakan baca ulang data.")

    def revise(self, loan, changes):
        values = {":current": loan["versi"], ":next": loan["versi"] + 1}
        names = {"#version": "versi"}
        assignments = ["#version = :next"]
        for index, (field, value) in enumerate(changes.items()):
            name, key = f"#field{index}", f":value{index}"
            names[name], values[key] = field, value
            assignments.append(f"{name} = {key}")
        try:
            self.client.update_item(
                TableName=self.table,
                Key=encode({"pk": loan["pk"]}),
                UpdateExpression="SET " + ", ".join(assignments),
                ConditionExpression=(
                    "#version = :current AND attribute_not_exists(waktuKembali) "
                    "AND attribute_not_exists(pengingatDiklaimPada)"
                ),
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=encode(values),
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict("Peminjaman sudah berubah. Silakan baca ulang data.") from error
            raise
        return {**loan, **changes, "versi": loan["versi"] + 1}

    def return_item(self, loan, timestamp):
        now_version = loan["versi"]
        actions = [
            {"Update": {
                "TableName": self.table,
                "Key": encode({"pk": loan["pk"]}),
                "UpdateExpression": "SET waktuKembali = :time, #version = :next",
                "ConditionExpression": "#version = :current AND attribute_not_exists(waktuKembali)",
                "ExpressionAttributeNames": {"#version": "versi"},
                "ExpressionAttributeValues": encode(
                    {":time": timestamp, ":next": now_version + 1, ":current": now_version}
                ),
            }},
            {"Delete": {
                "TableName": self.table,
                "Key": encode({"pk": f"AKTIF#{loan['kodeKomponen']}"}),
                "ConditionExpression": "idPeminjaman = :id",
                "ExpressionAttributeValues": encode({":id": loan["id"]}),
            }},
        ]
        try:
            self._transaction(actions, "Peminjaman sudah berubah. Silakan baca ulang data.")
        except Conflict:
            actual = self.get(loan["id"])
            if "waktuKembali" in actual:
                return actual
            raise
        return {**loan, "waktuKembali": timestamp, "versi": now_version + 1}

    def delete(self, loan):
        try:
            self.client.delete_item(
                TableName=self.table,
                Key=encode({"pk": loan["pk"]}),
                ConditionExpression=(
                    "attribute_exists(waktuKembali) AND #version = :current "
                    "AND attribute_not_exists(pengingatDiklaimPada)"
                ),
                ExpressionAttributeNames={"#version": "versi"},
                ExpressionAttributeValues=encode({":current": loan["versi"]}),
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict("Peminjaman sudah berubah. Silakan baca ulang data.") from error
            raise

    def create_request(self, request):
        anchor = {
            "pk": f"MENUNGGU#{request['kodeKomponen']}#{request['nim'].upper()}",
            "idPengajuan": request["id"],
        }
        actions = [
            {"Put": {"TableName": self.table, "Item": encode(item),
                     "ConditionExpression": "attribute_not_exists(pk)"}}
            for item in (request, anchor)
        ]
        self._transaction(actions, "Anda masih punya pengajuan yang menunggu untuk unit ini.")

    def get_request(self, request_id):
        response = self.client.get_item(
            TableName=self.table, Key=encode({"pk": f"AJUKAN#{request_id}"}), ConsistentRead=True,
        )
        if "Item" not in response:
            raise NotFound("ID pengajuan tidak ditemukan.")
        return decode(response["Item"])

    def list_requests(self):
        params = {
            "TableName": self.table, "ConsistentRead": True,
            "FilterExpression": "begins_with(pk, :prefix)",
            "ExpressionAttributeValues": encode({":prefix": "AJUKAN#"}),
        }
        while True:
            page = self.client.scan(**params)
            for item in page["Items"]:
                yield decode(item)
            if "LastEvaluatedKey" not in page:
                return
            params["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def _close_request(self, request, changes):
        values = {":current": request["versi"], ":next": request["versi"] + 1, ":wait": "Menunggu"}
        names = {"#version": "versi", "#status": "status"}
        assignments = ["#version = :next"]
        for index, (field, value) in enumerate(changes.items()):
            name, key = f"#f{index}", f":v{index}"
            names[name], values[key] = field, value
            assignments.append(f"{name} = {key}")
        return [
            {"Update": {
                "TableName": self.table, "Key": encode({"pk": request["pk"]}),
                "UpdateExpression": "SET " + ", ".join(assignments),
                "ConditionExpression": "#version = :current AND #status = :wait",
                "ExpressionAttributeNames": names, "ExpressionAttributeValues": encode(values),
            }},
            {"Delete": {
                "TableName": self.table,
                "Key": encode({"pk": f"MENUNGGU#{request['kodeKomponen']}#{request['nim'].upper()}"}),
            }},
        ]

    def approve_request(self, request, loan, changes):
        anchor = {"pk": f"AKTIF#{loan['kodeKomponen']}", "idPeminjaman": loan["id"]}
        actions = self._close_request(request, changes)
        actions += [
            {"Put": {"TableName": self.table, "Item": encode(item),
                     "ConditionExpression": "attribute_not_exists(pk)"}}
            for item in (loan, anchor)
        ]
        self._transaction(actions, "Unit sedang dipinjam atau pengajuan sudah diproses.")

    def reject_request(self, request, changes):
        self._transaction(self._close_request(request, changes), "Pengajuan sudah diproses. Muat ulang data.")

    def delete_request(self, request):
        try:
            self.client.delete_item(
                TableName=self.table, Key=encode({"pk": request["pk"]}),
                ConditionExpression="#status <> :wait AND #version = :current",
                ExpressionAttributeNames={"#status": "status", "#version": "versi"},
                ExpressionAttributeValues=encode({":wait": "Menunggu", ":current": request["versi"]}),
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict("Pengajuan masih menunggu atau sudah berubah.") from error
            raise

    def _transaction(self, actions, message):
        try:
            self.client.transact_write_items(TransactItems=actions)
        except ClientError as error:
            code = error.response["Error"]["Code"]
            reasons = error.response.get("CancellationReasons", [])
            conflicted = {"ConditionalCheckFailed", "TransactionConflict"}
            if code == "TransactionCanceledException" and any(
                reason.get("Code") in conflicted for reason in reasons
            ):
                raise Conflict(message) from error
            raise

    def claim_reminder(self, loan, stamp):
        try:
            self.client.update_item(
                TableName=self.table,
                Key=encode({"pk": loan["pk"]}),
                UpdateExpression="SET pengingatDiklaimPada = :stamp",
                ConditionExpression=(
                    "versi = :version AND attribute_not_exists(waktuKembali) "
                    "AND attribute_not_exists(pengingatTerkirimPada) "
                    "AND attribute_not_exists(pengingatDiklaimPada)"
                ),
                ExpressionAttributeValues=encode({":stamp": stamp, ":version": loan["versi"]}),
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def finish_reminder(self, loan, claim_stamp, sent_stamp=None):
        values = {":claim": claim_stamp}
        update = "REMOVE pengingatDiklaimPada"
        if sent_stamp:
            update = "SET pengingatTerkirimPada = :sent " + update
            values[":sent"] = sent_stamp
        self.client.update_item(
            TableName=self.table,
            Key=encode({"pk": loan["pk"]}),
            UpdateExpression=update,
            ConditionExpression="pengingatDiklaimPada = :claim",
            ExpressionAttributeValues=encode(values),
        )
