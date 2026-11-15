"""S3-compatible quarantine storage, with scoped presigning and bounded reads."""
import os,tempfile
from pathlib import Path
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from . import config

def enabled():return os.getenv("TULSHE_STORAGE_BACKEND","local")=="s3"

class S3Store:
    def __init__(self):
        endpoint=os.getenv("S3_ENDPOINT_URL","http://127.0.0.1:59000")
        self.bucket=os.getenv("S3_BUCKET","tulshe-quarantine")
        key=os.getenv("AWS_ACCESS_KEY_ID","tulshe_dev" if config.PROFILE=="cpu-dev" else "")
        secret=os.getenv("AWS_SECRET_ACCESS_KEY","tulshe_dev_storage_only" if config.PROFILE=="cpu-dev" else "")
        if not key or not secret:raise RuntimeError("S3 workload credentials are required")
        args={"aws_access_key_id":key,"aws_secret_access_key":secret,"region_name":os.getenv("AWS_DEFAULT_REGION","us-east-1"),"config":Config(signature_version="s3v4",s3={"addressing_style":"path"},connect_timeout=3,read_timeout=15,retries={"max_attempts":2})}
        self.client=boto3.client("s3",endpoint_url=endpoint,**args)
        self.public=boto3.client("s3",endpoint_url=os.getenv("S3_PUBLIC_ENDPOINT_URL",endpoint),**args)

    def ensure_bucket(self):
        try:self.client.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"]!=404:raise
            self.client.create_bucket(Bucket=self.bucket)

    def upload_url(self,key,mime,size):
        return self.public.generate_presigned_url("put_object",Params={"Bucket":self.bucket,"Key":key,"ContentType":mime,"ContentLength":size},ExpiresIn=900)

    def put_file(self,key,path,mime):
        self.client.upload_file(str(path),self.bucket,key,ExtraArgs={"ContentType":mime})

    def materialize(self,row,path):
        response=self.client.get_object(Bucket=self.bucket,Key=row["object_key"])
        encryption=row.get('metadata',{}).get('encryption');expected_size=encryption['ciphertext_size'] if encryption else row['size_bytes'];expected_mime='application/x-tulshe-envelope' if encryption else row['mime_type']
        if response["ContentLength"]!=expected_size or response.get("ContentType","").split(";")[0]!=expected_mime:
            response["Body"].close();raise ValueError("Object metadata differs from reservation")
        temporary=None;count=0
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            descriptor,name=tempfile.mkstemp(prefix=path.name+'.',suffix='.fetching',dir=path.parent)
            os.close(descriptor);temporary=Path(name)
            with temporary.open("wb") as output:
                for chunk in response["Body"].iter_chunks(65536):
                    count+=len(chunk)
                    if count>expected_size:raise ValueError("Object exceeded the reservation")
                    output.write(chunk)
            if count!=expected_size:raise ValueError("Object truncated")
            if encryption:
                import hashlib
                if hashlib.sha256(temporary.read_bytes()).hexdigest()!=encryption['ciphertext_sha256']:raise ValueError('Ciphertext integrity failed')
            temporary.replace(path)
        finally:
            response["Body"].close()
            if temporary:temporary.unlink(missing_ok=True)

    def delete(self,key):self.client.delete_object(Bucket=self.bucket,Key=key)

    def seal(self,key,checksum,validated_path,mime):
        sealed=f"validated/{key}/{checksum}"
        # The quarantine key may still be overwritten through a live presign.
        # Publish only the exact local bytes which passed checksum and decoding.
        self.put_file(sealed,validated_path,mime)
        self.delete(key)
        return sealed

    def multipart_reserve(self,key,mime):
        return self.client.create_multipart_upload(Bucket=self.bucket,Key=key,ContentType=mime)["UploadId"]

    def multipart_part_url(self,key,upload_id,part):
        if not isinstance(part,int) or not 1<=part<=10000:raise ValueError("Invalid part number")
        return self.public.generate_presigned_url("upload_part",Params={"Bucket":self.bucket,"Key":key,"UploadId":upload_id,"PartNumber":part},ExpiresIn=900)

    def multipart_complete(self,key,upload_id,parts):
        return self.client.complete_multipart_upload(Bucket=self.bucket,Key=key,UploadId=upload_id,MultipartUpload={"Parts":parts})

    def multipart_abort(self,key,upload_id):self.client.abort_multipart_upload(Bucket=self.bucket,Key=key,UploadId=upload_id)
